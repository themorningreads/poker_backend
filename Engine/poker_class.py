# Poker Class Python file

from enum import Enum
from enum import IntEnum
import random
from dataclasses import dataclass

Suit = Enum('SUIT', {
    'c':1, 'd':2,'h':3,'s':4
})


Rank = IntEnum('RANK', {
    '2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8, '9': 9, '10': 10,
    'J': 11, 'Q': 12, 'K': 13, 'A': 14
})

AI_NAMES = {"Kevin", "Leela", "Madhuri", "George", "Thomas", "Ranjan", "Ramya", "Kiran", "Yadav", "Pooja", "Pulkit"}

class GameActions(Enum):
    Check = 1; Call = 2; Raise = 3; Fold = 4; All_in = 5

@dataclass
class EngineCallbacks:
    on_state_change: object
    on_log: object
    on_human_turn: object
    pace_delay: object
    is_paused: object
    on_thought: object
    


@dataclass
class Personality:
    name: str
    aggression: float # raise vs call
    bluff_frequency: float
    tightness: float # hand-strength threshold to play at all
    risk_tolerance: float # willingness to go all-in
    tilt_factor: float # change to aggressiveness on losses
    voice: str # tone type (cocky, paranoid, manic)

@dataclass
class Action:
    player_name: str
    action_type: GameActions
    amount: float = 0.0

@dataclass
class AIThought:
    player_name: str
    reasoning: str
    action: Action

PERSONALITIES = {
    "shark": Personality("The Shark", aggression=0.8, bluff_frequency=0.3, tightness=0.7, risk_tolerance=0.6, tilt_factor=0.1, voice="calculating, clipped"),
    "maniac": Personality("The Maniac", aggression=0.95, bluff_frequency=0.6, tightness=0.2, risk_tolerance=0.9, tilt_factor=0.4, voice="erratic, trash-talking"),
    "rock": Personality("The Rock", aggression=0.3, bluff_frequency=0.05, tightness=0.9, risk_tolerance=0.2, tilt_factor=0.05, voice="dry, overly cautious"),
    "fish": Personality("The Fish", aggression=0.5, bluff_frequency=0.4, tightness=0.1, risk_tolerance=0.7, tilt_factor=0.5, voice="naive, overconfident"),
}


class WinPriority(IntEnum):
    ROYAL_FLUSH = 1; STRAIGHT_FLUSH = 2; FOUR_OF_A_KIND = 3; FULL_HOUSE = 4; FLUSH=5; STRAIGHT = 6;
    THREE_OF_A_KIND = 7; TWO_PAIR = 8; PAIR = 9; HIGH_CARD = 10;

@dataclass
class HandResult:
    category: WinPriority          # e.g. TWO_PAIR
    tiebreakers: tuple             


class Player:
    
    def __init__(self, name, is_human : bool, cash: int, personality=None):
        self.name = name
        self.is_human = is_human
        self.cash = cash
        self.hand = []
        self.current_bet = 0
        self.total_bet = 0
        self.folded = False
        self.all_in = False
        self.personality = personality

    def __repr__(self):
        return f"{self.name} is Human: {self.is_human} and cards are {self.hand} with Cash: {self.cash}."

    def receive_card(self, card):
        return self.hand.append(card)
    
    def public_view(self):
        return {
            "name": self.name,  
            "cash": self.cash,
            "current_bet": self.current_bet,
            "folded": self.folded,
            "all_in": self.all_in
        }

class Card:

    def __init__(self, rank, suit):
        self.rank = rank
        self.suit = suit
    
    def __repr__(self):
        return f"{self.rank.name}{self.suit.name}"
    
# these will have the game mechanics - shuffle, burn, deal
class Deck:

    def __init__(self):
        self.cards = []
        self.build()

    def __iter__(self):
        return iter(self.cards)

    def __len__(self):
        return len(self.cards)

    def __repr__(self):
        card_strings = [f"{card.rank.name} {card.suit.name}" for card in self.cards]
        return f"Deck(cards = {card_strings})"

    def build(self):
        self.cards = [Card(r,s) for r in Rank for s in Suit]
    
    def shuffle(self):
        return random.shuffle(self.cards)
    
    def deal_many(self, count):
        return [self.deal_one() for _ in range(count)]
    
    def burn_one(self):
        self.cards.pop()
    
    def deal_one(self):
        return self.cards.pop() if self.cards else "Empty Deck"