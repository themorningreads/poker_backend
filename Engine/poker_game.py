import asyncio
from dataclasses import dataclass
import random
import time
from Engine import poker_class as pc
from Engine import poker_eval as pe

SUIT_SYMBOLS: dict[str, str] = {
    "c": "♣",
    "d": "♦",
    "h": "♥",
    "s": "♠",
}

def format_card_label(card) -> str:
    raw = str(card).strip()
    if not raw:
        return ""
    last_char = raw[-1].lower()
    if last_char in SUIT_SYMBOLS:
        return f"{raw[:-1]}{SUIT_SYMBOLS[last_char]}"
    parts = raw.rsplit(" ", 1)
    if len(parts) == 2 and parts[1].lower() in SUIT_SYMBOLS:
        return f"{parts[0]}{SUIT_SYMBOLS[parts[1].lower()]}"
    return raw

@dataclass
class PokerEngine:
    def __init__(self, players: list[pc.Player],big_blind: float, callbacks: pc.EngineCallbacks, 
                 blind_increase_after: int = 50, blind_multiplier: float = 1.05):
        self.players = players
        self.big_blind = float(big_blind)
        self.cb = callbacks
        self.blind_increase_after = blind_increase_after
        self.blind_multiplier = blind_multiplier

        self.hand_number = 0
        self.dealer_index = 0
        self.pot = 0.0
        self.current_bet = 0.0
        self.min_raise = float(big_blind)
        self.street = "Waiting"
        self.community_cards: list[pc.Card] = []
        self.active_player_idx: int | None = None
        self.reveal_all = False
        self.running = False
    
    @property
    def small_blind(self):
        return max(1, int(self.big_blind//2))

    async def _wait_if_paused(self):
        while self.cb.is_paused and self.cb.is_paused():
            await asyncio.sleep(0.2)
    
    async def _pace(self, kind: str = "action"):
        await self._wait_if_paused()
        if self.cb.pace_delay:
            await self.cb.pace_delay(kind)

    async def push_state(self):
        if self.cb.on_state_change:
            await self.cb.on_state_change({
                "hand_number": self.hand_number,
                "dealer_index": self.dealer_index,
                "pot": self.pot,
                "current_bet": self.current_bet,
                "big_blind": self.big_blind,
                "street": self.street,
                "community_cards": list(self.community_cards),
                "active_player_index": self.active_player_idx,
                "reveal_all": self.reveal_all,
                "players": self.players
            })
    
    async def log(self, msg: str):
        if self.cb.on_log:
            await self.cb.on_log(msg)
    
    def _active_in_hand(self) -> list[pc.Player]:
        return [p for p in self.players if not p.folded]

    def _can_act(self) -> list[pc.Player]:
        return [p for p in self.players if not p.folded and not p.all_in and p.cash > 0]

    def _reset_street_bets(self):
        for p in self.players:
            p.current_bet = 0.0
        self.current_bet = 0.0
        self.min_raise = self.big_blind

    def active_players(self) -> list[pc.Player]:
        return [p for p in self.players if not p.folded and (p.all_in or p.cash > 0)]
    
    def _next_seat_idx(self, idx: int) -> int:
        return (idx + 1) % len(self.players)

    def _ai_decide(self, player: pc.Player) -> pc.AIThought:
    # Assigning a random personality, in case it is not assigned
        if player.personality is None:
            player.personality = random.choice(list(pc.PERSONALITIES.values()))
        personality = player.personality

        to_call = max(0.0, self.current_bet - player.current_bet)
        # stack_to_pot_ratio = player.cash/pot
        cards_to_come = 5 - len(self.community_cards)
        if cards_to_come != 5:
            outs = pe.count_outs(player.hand, self.community_cards)
            equity = pe.outs_to_equity(outs, cards_to_come)
            call_math = pe.should_call(player.hand, self.community_cards,to_call, self.pot)
        
        if cards_to_come == 5:
            hand_strength = pe.preflop_strength(player.hand)
        else:
            result = pe.best_hand(player.hand + self.community_cards)
            hand_strength = pe.normalized_strength(result.category)

        odds = pe.pot_odds(self.pot, to_call)
        fold_threshold = 0.15 + personality.tightness * 0.15
        effective_threshold = max(fold_threshold, odds)
        raise_threshold = 0.5 + (1 - personality.aggression) * 0.3
        is_bluffing = hand_strength < effective_threshold and random.random() < personality.bluff_frequency
        effective_strength = 0.75 if is_bluffing else hand_strength

        if to_call == 0 and effective_strength <= raise_threshold:
            thought = f"{player.name} checks. There's nothing to lose by staying here a little more."
            action_to_take = pc.Action(player.name, pc.GameActions.Check, amount=0.0)
        elif effective_strength < effective_threshold:
            thought = (f"{player.name} folds — strength {hand_strength:.2%} below "
                        f"required {effective_threshold:.2%} (fold_floor={fold_threshold:.2%}, "
                        f"pot_odds={odds:.2%}).")
            action_to_take = pc.Action(player.name, pc.GameActions.Fold, amount = 0.0)

        elif effective_strength > raise_threshold:
            raise_amt = round(self.pot * (0.3 + personality.aggression * 0.7),0)
            max_possible = player.cash - to_call

            if personality.risk_tolerance > 0.75 and random.random() < personality.risk_tolerance:
                action_to_take = pc.Action(player.name, pc.GameActions.All_in, amount=player.cash)
                if is_bluffing:
                    thought = f"{player.name} goes All-in: {player.cash} - hand strength: {hand_strength: .2%} - hoping folds"
                else:
                    thought = f"{player.name} goes All-in: {player.cash} - hand strength: {hand_strength: .2%} - I'll take the pot"
            else:
                raise_amt = min(raise_amt, max(max_possible,0))
                pot_odds = pe.pot_odds(self.pot, raise_amt)
                action_to_take = pc.Action(player.name, pc.GameActions.Raise, amount=raise_amt)
                if is_bluffing:
                    thought = f"{player.name} Raises: ₹{player.cash} with pot odds {pot_odds: .2%} without backing."
                else:
                    thought = f"{player.name} Raises: ₹{player.cash} - hand strength: {hand_strength: .2%}."
        
        else:
            action_to_take = pc.Action(player.name, pc.GameActions.Call, amount=min(to_call, player.cash))
            thought = (f"{player.name} calls ₹{to_call} - hand strength is {hand_strength: .2%}")
        
        return pc.AIThought(player.name, reasoning=thought, action=action_to_take)

    async def _apply_action(self, player: pc.Player, action: pc.Action) -> pc.GameAction:
        to_call = max(0.0, self.current_bet - player.current_bet)
        act_type = action.action_type

        if act_type == pc.GameActions.Fold:
            player.folded = True
            await self.log(f"{player.name} folds")

        elif act_type == pc.GameActions.Check:
            if to_call > 0:
                raise ValueError(f"{player.name} tried to check facing a bet of ₹{to_call}")
            await self.log(f"{player.name} checks.")

        elif act_type == pc.GameActions.Call:
            pay = min(to_call, player.cash)
            player.cash -= pay
            player.current_bet += pay
            player.total_bet += pay
            self.pot += pay
            if player.cash == 0:
                player.all_in = True
                await self.log(f"{player.name} calls ₹{to_call} and is ALL-IN")
            else:
                await self.log(f"{player.name} calls ₹{to_call}.")

        elif act_type == pc.GameActions.Raise:
            raise_by = max(self.min_raise, float(action.amount))
            target_bet = to_call + raise_by
            needed = max(0.0, target_bet - player.current_bet)
            pay = min(needed, player.cash)
            actual_new_bet = player.current_bet + pay

            if actual_new_bet > self.current_bet:
                diff = actual_new_bet - self.current_bet
                if diff >= self.min_raise:
                    self.min_raise = diff
                self.current_bet = actual_new_bet

            player.cash -= pay
            player.current_bet += pay
            player.total_bet += pay
            self.pot += pay
            if player.cash == 0:
                player.all_in = True
                await self.log(f"{player.name} raises ₹{player.current_bet: .0f} and is ALL-IN")
            else:
                await self.log(f"{player.name} raises ₹{player.current_bet: .0f}")

        elif act_type == pc.GameActions.All_in:
            pay = player.cash
            player.current_bet += pay
            player.total_bet += pay
            self.pot += pay
            player.cash = 0
            player.all_in = True
            if player.current_bet > self.current_bet:
                self.current_bet = player.current_bet
                await self.log(f"{player.name} raises ₹{player.current_bet: .0f} and is ALL-IN")
    
    async def _betting_round(self, start_idx: int):
        needs_to_act = {i for i,p in enumerate(self.players)
                        if not p.folded and not p.all_in and p.cash > 0
                        }
        if len(needs_to_act) <= 1 and all(
            self.players[i].current_bet == self.current_bet for i in needs_to_act
        ):
            return
        idx = start_idx
        while needs_to_act:
            if len([p for p in self.players if not p.folded]) <= 1:
                break
        
            player = self.players[idx]
            if idx not in needs_to_act or player.folded or player.all_in or player.cash <= 0:
                needs_to_act.discard(idx)
                idx = self._next_seat_idx(idx)
                continue

            await self._wait_if_paused()
            self.active_player_idx = idx
            await self.push_state()

            prev_bet = self.current_bet

            if getattr(player, "is_human", False) and self.cb.on_human_turn:
                action = await self.cb.on_human_turn(player, self)
            else:
                thought_obj = self._ai_decide(player)
                if self.cb.on_thought:
                    await self.cb.on_thought(thought_obj)
                if self.cb.pace_delay:
                    await self.cb.pace_delay("action")
                action = thought_obj.action
            
            await self._apply_action(player, action)
            needs_to_act.discard(idx)

            # Re-raise all players, if the bet is raised
            if self.current_bet > prev_bet:
                needs_to_act = {
                    i for i, p in enumerate(self.players)
                    if i != idx and not p.folded and not p.all_in and p.cash > 0
                }

            await self.push_state()
            if self.cb.pace_delay:
                await self.cb.pace_delay("post_action")
            
            idx = self._next_seat_idx(idx)
        
        self.active_player_idx = None

    
    async def _showdown(self):
        hand = {}
        rem_players = [p for p in self.players if not p.folded]

        # if no player, return
        if not rem_players:
            return
        
        # if one player, give pot to the one player
        if len(rem_players) == 1:
            winner = rem_players[0]
            winner.cash += self.pot
            await self.log(f"{winner.name} wins uncontested the pot of ₹{self.pot :.0f}")
            self.pot = 0.0
            await self.push_state()
            if self.cb.pace_delay:
                await self.cb.pace_delay("showdown")
            return
        
        # if multiple, evaluate basis hand
        evals = {
            p.name: pe.best_hand(p.hand + self.community_cards)
            for p in rem_players
        }
        for p in rem_players:
            res = evals[p.name]
            cards_str = " ".join(format_card_label(str(c)) for c in p.hand)
            await self.log(f"{p.name} shows [{cards_str}] — {res.category.name}")
        
        contributors = [p for p in self.players if p.total_bet > 0]
        bet_levels = sorted({p.total_bet for p in contributors})
        prev_level = 0.0

        for level in bet_levels:
            slice_per_player = level - prev_level
            if slice_per_player <= 0:
                continue
        
            eligible_contributors = [p for p in contributors if p.total_bet >= level]
            pot_slice = slice_per_player * len(eligible_contributors)
            eligible_winners = [p for p in rem_players if p.total_bet >= level]

            if not eligible_winners:
                return
            
            best_score = max(evals[p.name].tiebreakers for p in eligible_winners)
            winners = [p for p in eligible_winners if evals[p.name].tiebreakers == best_score]

            share = round(pot_slice/len(winners),2)
            for w in winners:
                w.cash += share

            names = ", ".join(w.name for w in winners)
            hand_label = evals[winners[0].name].category.name
            await self.log(f"{names} wins {pot_slice:.0f} with {hand_label}!")
            prev_level = level

        self.pot = 0.0
        await self.push_state()
        if self.cb.pace_delay:
            await self.cb.pace_delay("showdown")

    def _post_blind(self, player: pc.Player, amount: float) -> float:
        paid = min(player.cash, float(amount))
        player.cash -= paid
        player.current_bet += paid
        player.total_bet += paid
        self.pot += paid
        if player.cash == 0:
            player.all_in = True
        return paid
    
    def _active_seat_indices(self) -> list[int]:
        return [i for i, p in enumerate(self.players) if p.cash > 0]
    
    def _next_active_idx(self, start_idx: int, active_seat: set[int]) -> int:
        n = len(self.players)
        for offset in range(1,n+1):
            next = (start_idx + offset) % n
            if next in active_seat:
                return next
        return start_idx
    
    async def _play_hand(self, hand_num: int):
        self.hand_num = hand_num
        self.street = "Pre-flop"
        self.pot = 0.0
        self.current_bet = 0.0
        self.min_raise = float(self.big_blind)
        self.community_cards = []
        self.active_player_idx = None

        active_indices = self._active_seat_indices()
        if len(active_indices) < 2:
            return
        
        if self.dealer_index not in active_indices:
            self.dealer_index = active_indices[0]
        else:
            self.dealer_index = self._next_active_idx(self.dealer_index,set(active_indices))
        
        for p in self.players:
            p.hand = []
            p.folded = p.cash <= 0
            p.all_in = False
            p.current_bet = 0.0
            p.total_bet = 0.0

        in_hand = {i for i,p in enumerate(self.players) if not p.folded}

        # Assign Small and Big Blind Players, this rotates
        if len(in_hand) == 2:
            sb_idx = self.dealer_index
            bb_idx = self._next_active_idx(sb_idx, in_hand)
        else:
            sb_idx = self._next_active_idx(self.dealer_index, in_hand)
            bb_idx = self._next_active_idx(sb_idx, in_hand)
        
        sb_player = self.players[sb_idx]
        bb_player = self.players[bb_idx]

        sb_paid = self._post_blind(sb_player, self.small_blind)
        bb_paid = self._post_blind(bb_player, self.big_blind)
        self.current_bet = max(sb_paid, bb_paid)
        self.min_raise = float(self.big_blind)

        await self.log(f"--- Hand #{hand_num} | Blinds ₹{self.small_blind:.0f}/{self.big_blind:.0f} ---")
        await self.log(f"{sb_player.name} posts Small Blind ₹{sb_paid:.0f}, {bb_player.name} posts Big Blind ₹{bb_paid:.0f}.")

        deck = pc.Deck()
        deck.shuffle()
        for _ in range(2):
            for idx in active_indices:
                self.players[idx].hand.append(deck.deal_one())
        
        await self.push_state()
        if self.cb.pace_delay:
            await self.cb.pace_delay("deal")

        preflop_start = self._next_active_idx(bb_idx, in_hand)
        await self._betting_round(preflop_start)

        in_hand = {i for i, p in enumerate(self.players) if not p.folded}
        first_to_act = self._next_active_idx(self.dealer_index, in_hand)

        streets = [("Flop",3),("Turn",1),("River",1)]
        for street_name, card_count in streets:
            contenders = [p for p in self.players if not p.folded]
            self.street = street_name
            can_bet = [p for p in contenders if not p.all_in and p.cash > 0]
            if len(contenders) <= 1:
                break

            self._reset_street_bets()
            self.current_bet = 0.0
            self.min_raise = float(self.big_blind)

            # Add community cards basis the street
            dealt = deck.deal_many(card_count)
            self.community_cards.extend(dealt)
            cards_text = " ".join(format_card_label(str(c)) for c in dealt if c)
            await self.log(f"In the {street_name}, cards come up are : [{cards_text}]")
            await self.push_state()
            if self.cb.pace_delay:
                await self.cb.pace_delay("action")

            if len(can_bet) >=2:
                await self._betting_round(first_to_act)

        await self._showdown()
    
    async def _run_freezeout(self, max_hands: int = 500):
        self.running = True
        hand_num = 1
        try:
            while hand_num <= max_hands:
                await self._wait_if_paused()

                alive = [p for p in self.players if p.cash > 0]
                if len(alive) <= 1:
                    break

                blind_interval = getattr(self, "blind_increase_after", 0)
                if blind_interval and hand_num > 1 and (hand_num - 1) % blind_interval == 0:
                    self.big_blind *= self.blind_multiplier
                    await self.log(f"Blinds increased to {self.small_blind:.0f}/{self.big_blind:.0f}")

                await self._play_hand(hand_num)

                for p in self.players:
                    if p.cash <= 0 and not getattr(p, "_eliminated_logged", False):
                        p._eliminated_logged = True
                        await self.log(f"{p.name} is eliminated!")

                hand_num += 1
                if self.cb.pace_delay:
                    await self.cb.pace_delay("hand_end")

            alive = [p for p in self.players if p.cash > 0]
            if len(alive) == 1:
                await self.log(f"Tournament complete — {alive[0].name} wins the freezeout!")
        finally:
            self.running = False
            self.active_player_idx = None
            await self.push_state()