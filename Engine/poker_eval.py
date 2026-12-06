# Poker Card

from collections import Counter
from itertools import combinations
from dataclasses import dataclass
from Engine.poker_class import *
import math


def best_hand(cards):
    best = None

    for combo in combinations(cards,5):
        result = evaluate_five(combo)

        # Ranks are starting at 1 from ROYAL_FLUSH, so we want the better rank (i.e. lower one)
        if best is None or rank_key(result) < rank_key(best):
            best = result
            
    return best

def rank_key(result: HandResult):
    if result is None: return None
    else:
        return (result.category.value, *[-t for t in result.tiebreakers])

def normalized_strength(category: WinPriority) -> float:
    return 1.0 - ((category.value - 1) / 9)

def evaluate_five(cards):
    # Only 5 cards are coming in here, that's the default
    ranks = sorted([c.rank for c in cards], reverse=True)
    suits = [c.suit for c in cards]
    rank_counts = {}

    for r in ranks:
        rank_counts[r] = rank_counts.get(r,0) + 1
    
    # Check if all 5 cards being evaluated are same suit
    is_flush = len(set(suits)) == 1
    is_straight, straight_high = check_straight(ranks)

    # ROYAL FLUSH + STRAIGHT FLUSH
    if is_straight and is_flush:
        if straight_high == 14: # ACE-HIGH, ROYAL FLUSH
            return HandResult(WinPriority.ROYAL_FLUSH, (straight_high,))
        return HandResult(WinPriority.STRAIGHT_FLUSH, (straight_high,))

    # Sort by freqeuenct, then by rank
    unique_count = sorted(rank_counts.items(),key = lambda x: (-x[1],-x[0]))

    # FOUR OF A KIND
    if unique_count[0][1] == 4:
        return HandResult(WinPriority.FOUR_OF_A_KIND, (unique_count[0][0],unique_count[1][0]))
    
    if unique_count[0][1] == 3 and unique_count[1][1] == 2:
        return HandResult(WinPriority.FULL_HOUSE, (unique_count[0][0],unique_count[1][0]))
    
    if is_flush:
        return HandResult(WinPriority.FLUSH, tuple(ranks))
    
    if is_straight:
        return HandResult(WinPriority.STRAIGHT, (straight_high,))
    
    if unique_count[0][1] == 3:
        rem_cards = sorted([r for r,c in unique_count[1:]], reverse=True)
        return HandResult(WinPriority.THREE_OF_A_KIND, (unique_count[0][0], *rem_cards))
    
    if unique_count[0][1] == 2 and unique_count[1][1] == 2:
        pair_ranks = sorted([unique_count[0][0], unique_count[1][0]], reverse=True)
        return HandResult(WinPriority.TWO_PAIR, (*pair_ranks, unique_count[2][0]))
    
    if unique_count[0][1] == 2:
        rem_cards = sorted([r for r,c in unique_count[1:]], reverse=True)
        return HandResult(WinPriority.PAIR, (unique_count[0][0],*rem_cards))

    return HandResult(WinPriority.HIGH_CARD, tuple(ranks))


# Returning if it is Check and the high card (Ace-high straight)
def check_straight(ranks):
    unique_ranks = sorted(set(ranks), reverse=True)
    if len(unique_ranks) < 5:
        return False, None
    
    # Check for the A-2-3-4-5 case
    if set([14,2,3,4,5]).issubset(set(unique_ranks)):
        return True, 5
    
    # Run default checks. Need to check only len-4 times (3 for 7 cards, 2 for 6, and 1 for 5 cards)
    for i in range(len(unique_ranks) - 4):
        eval_window = unique_ranks[i: i+5]
        if eval_window[0] - eval_window[4] == 4:
            return True, eval_window[0]

    # Default
    return False, None

def chen_formula(hole_cards):
    # Run this only at pre-flop
    # Initialize scoring mechanism for gaps and cards
    cards = {Rank["A"]: 10, Rank["K"]: 8,Rank["Q"]: 7, Rank["J"]:6}
    gap_points = {0: 0, 1: -1, 2: -2, 3: -4}

    sorted_cards = sorted([c.rank for c in hole_cards], reverse=True)
    sorted_suit = set([c.suit for c in hole_cards])

    rank_value = cards.get(sorted_cards[0]) if sorted_cards[0] in cards else sorted_cards[0]/2

    # Take the high card only
    if sorted_cards[0] == sorted_cards[1]:
        rank_value *= 2

    if len(sorted_suit) == 1:
        rank_value += 2
    
    rank_value -= gap_points.get(sorted_cards[0] - sorted_cards[1])
    
    if (sorted_cards[0]-sorted_cards[1]<=1)and (sorted_cards[0] < Rank["Q"] and sorted_cards[1]< Rank["Q"]):
        rank_value += 1

    return math.ceil(rank_value)


def pot_odds(pot, to_call):
    if to_call == 0:
        return 0.0
    else: return to_call/(pot + to_call)

def all_cards():
    return [Card(r,s) for r in Rank for s in Suit]

def unseen_cards(hole_cards, community_cards):
    # Total Known cards is the hole_cards (player.cards) and community_cards
    known_set = {(c.rank, c.suit) for c in list(hole_cards) + list(community_cards)}
    return [c for c in all_cards() if (c.rank, c.suit) not in known_set]

def count_outs(hole_cards, community_cards, min_category = WinPriority.PAIR):

    # No point calling this after River
    if len(community_cards) == 5:
        return 0
    
    outs = 0
    known_cards = hole_cards + community_cards
    current_best = best_hand(known_cards)
    unknown_cards = unseen_cards(hole_cards, community_cards)
    for card in unknown_cards:
        new_set = best_hand(known_cards + [card])
        if rank_key(new_set) < rank_key(current_best) and (new_set.category.value <= min_category.value):
            outs += 1
    return outs

def outs_to_equity(outs, cards_to_come):
    multiplier = 4 if cards_to_come == 2 else 2
    return min(outs * multiplier/100, 1.0)

def expected_value(pot, current_bet, outs, cards_to_come):
    return pot*outs_to_equity(outs, cards_to_come) - current_bet*(1-outs_to_equity(outs, cards_to_come))

def should_call(hole_cards, community_cards, to_call, pot):
    cards_to_come = 5 - len(community_cards)

    if cards_to_come == 0:
        return None
    
    outs = count_outs(hole_cards, community_cards)
    equity = outs_to_equity(outs, cards_to_come)
    odds = pot_odds(pot, to_call)

    return equity >= odds

def preflop_strength(hole_cards):
    # Running at pre-flop. define the strength
    # Lot of heuristics, so need to be clear

    r1, r2 = sorted([c.rank for c in hole_cards], reverse=True)
    suited = hole_cards[0].suit == hole_cards[1].suit
    is_pair = r1 == r2

    hand_score = (r1 - 2)/(14 - 2) * 0.5 # 50% is via card, rest is with suit, straight prob

    # AA is top, needs to be at 1 within preflop_strength.
    # These are heuristics

    if is_pair:
        hand_score += 0.15 + r1/14 * 0.35
    else:
        hand_score += (r2 - 2)/(14-2)*0.15 # A-K should be scored higher than A-2
        if (r1 - r2) <= 4:
            hand_score += 0.05 # Possibility of straight
        if suited:
            hand_score += 0.1 # possibility of flush

    return min(hand_score,1)