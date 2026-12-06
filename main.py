import asyncio
import json
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from Engine import poker_class as pc
from Engine.poker_game import PokerEngine

import os
import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SUIT_MAP = {
    "c": "clubs",
    "d": "diamonds",
    "h": "hearts",
    "s": "spades",
    "clubs": "clubs",
    "diamonds": "diamonds",
    "hearts": "hearts",
    "spades": "spades",
}


@app.get("/api/personalities")
def get_personalities():
    return {"personalities": list(pc.PERSONALITIES.keys())}


def parse_card_for_flutter(card, is_face_up: bool) -> dict:
    raw = str(card).strip()
    if len(raw) >= 2:
        suit_char = raw[-1].lower()
        rank = raw[:-1]
        suit = SUIT_MAP.get(suit_char, "spades")
        return {"rank": rank, "suit": suit, "isFaceUp": is_face_up}
    return {"rank": raw, "suit": "spades", "isFaceUp": is_face_up}


@app.websocket("/ws/game")
async def game_websocket(websocket: WebSocket):
    await websocket.accept()

    logs_buffer: list[str] = []
    latest_thoughts: dict[str, str] = {}
    human_action_future: asyncio.Future | None = None
    is_paused = False
    is_god_mode = False
    engine_task: asyncio.Task | None = None

    def build_flutter_payload(state: dict) -> dict:
        players_list = state.get("players", [])
        active_idx = state.get("active_player_index")
        reveal_all = state.get("reveal_all", False)
        street = state.get("street", "Waiting")
        pot = int(state.get("pot", 0))
        current_bet = float(state.get("current_bet", 0.0))

        serialized_players = []
        call_amount = 0
        is_human_turn = False

        for idx, p in enumerate(players_list):
            is_human = getattr(p, "is_human", False)
            is_ai = not is_human
            is_turn = (idx == active_idx)

            if is_turn and is_human:
                is_human_turn = True
                call_amount = int(max(0.0, current_bet - getattr(p, "current_bet", 0.0)))

            show_cards = is_human or is_god_mode or reveal_all
            cards = [parse_card_for_flutter(c, show_cards) for c in getattr(p, "hand", [])]

            pers_obj = getattr(p, "personality", None)
            pers_name = getattr(pers_obj, "name", str(pers_obj)) if pers_obj else "Human"

            serialized_players.append({
                "name": p.name,
                "isAI": is_ai,
                "personality": "Human" if is_human else pers_name,
                "chips": int(getattr(p, "cash", 0)),
                "holeCards": cards,
                "aiThought": latest_thoughts.get(p.name, "") if (is_ai and is_god_mode) else "",
                "isTurn": is_turn,
                "folded": getattr(p, "folded", False),
                "allIn": getattr(p, "all_in", False),
            })

        community = [
            parse_card_for_flutter(c, True)
            for c in state.get("community_cards", [])
        ]

        return {
            "potSize": pot,
            "street": street,
            "communityCards": community,
            "players": serialized_players,
            "gameLogs": logs_buffer[-40:],
            "isGodMode": is_god_mode,
            "isHumanTurn": is_human_turn,
            "callAmount": call_amount,
            "minRaise": int(getattr(engine, "min_raise", 200)),
        }

    # --- Engine Callbacks ---
    async def on_state_change(state: dict):
        payload = build_flutter_payload(state)
        await websocket.send_json(payload)

    async def on_log(msg: str):
        logs_buffer.append(msg)

    async def on_thought(thought_obj: pc.AIThought):
        latest_thoughts[thought_obj.player_name] = thought_obj.reasoning

    async def pace_delay(kind: str):
        delays = {
            "deal": 0.6,
            "action": 1.0,
            "post_action": 0.5,
            "showdown": 2.5,
            "hand_end": 1.5,
        }
        await asyncio.sleep(delays.get(kind, 0.5))

    async def on_human_turn(player: pc.Player, eng: PokerEngine) -> pc.Action:
        nonlocal human_action_future
        loop = asyncio.get_running_loop()
        human_action_future = loop.create_future()

        # Force a state push so Flutter enables the Fold/Call/Raise buttons
        await eng.push_state()

        # Wait here until Flutter sends the player's button tap
        action_data = await human_action_future
        human_action_future = None

        act_str = action_data.get("action", "FOLD").upper()
        amount = float(action_data.get("amount", 0))

        action_map = {
            "FOLD": pc.GameActions.Fold,
            "CHECK": pc.GameActions.Check,
            "CALL": pc.GameActions.Call,
            "RAISE": pc.GameActions.Raise,
            "ALL_IN": pc.GameActions.All_in,
        }
        chosen_enum = action_map.get(act_str, pc.GameActions.Fold)
        return pc.Action(player.name, chosen_enum, amount=amount)

    try:
        # 1. Wait for GameConfig from Flutter LobbyScreen
        init_raw = await websocket.receive_text()
        init_data = json.loads(init_raw)

        is_god_mode = init_data.get("isGodMode", False)
        players_cfg = init_data.get("players", [])
        starting_chips = float(init_data.get("startingChips", 10000))
        big_blind = float(init_data.get("bigBlind", 100))

        # 2. Build pc.Player objects matching your poker_class.py
        engine_players: list[pc.Player] = []
        default_personality = next(iter(pc.PERSONALITIES.values()))
        for p_cfg in players_cfg:
            is_ai = p_cfg.get("isAI", True)
            pers_key = p_cfg.get("personality", "")
            personality_obj = None
            if is_ai:
                personality_obj = pc.PERSONALITIES.get(pers_key) or default_personality

            player_obj = pc.Player(
                name=p_cfg.get("name", "Player"),
                cash=float(p_cfg.get("chips", starting_chips)),
                personality=personality_obj,
                is_human=not is_ai,
            )
            engine_players.append(player_obj)

        callbacks = pc.EngineCallbacks(
            on_state_change=on_state_change,
            on_log=on_log,
            on_thought=on_thought,
            on_human_turn=on_human_turn,
            pace_delay=pace_delay,
            is_paused=lambda: is_paused,
        )

        engine = PokerEngine(
            players=engine_players,
            big_blind=big_blind,
            callbacks=callbacks,
        )

        # 3. Start the freezeout tournament loop in the background
        engine_task = asyncio.create_task(engine._run_freezeout())

        # 4. Listen for incoming actions or pause/resume commands from Flutter
        while True:
            msg_raw = await websocket.receive_text()
            msg = json.loads(msg_raw)
            cmd = msg.get("action", "").upper()

            if cmd == "PAUSE":
                is_paused = True
            elif cmd == "RESUME":
                is_paused = False
            elif human_action_future and not human_action_future.done():
                human_action_future.set_result(msg)

    except WebSocketDisconnect:
        print("Flutter client disconnected.")
    finally:
        if engine_task and not engine_task.done():
            engine_task.cancel()