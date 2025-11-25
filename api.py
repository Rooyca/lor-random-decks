import random
import json
from typing import List, Dict, Optional
from dataclasses import dataclass, asdict
from lor_deckcodes import LoRDeck, CardCodeAndCount
from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse

app = FastAPI(title="LoR Deck Generator API")

@dataclass
class DeckConfig:
    """Configuration for deck generation"""
    total_cards: int = 40
    min_champions: int = 0
    max_champions: int = 6
    use_runeterran: bool = True
    mana_curve_bias: Optional[str] = None  # None, "aggro", "midrange", "control"
    
    # For "crafted" decks
    prefer_three_copies: bool = False  # Use 3 copies when possible
    balance_spell_unit_ratio: bool = False  # Try to balance spells and units


@dataclass
class DeckInfo:
    """Information about a generated deck"""
    deck_code: str
    regions: List[str]
    champion_count: int
    champion_names: List[str]
    total_cards: int
    mana_curve: Dict[str, int]  # cost -> count
    card_types: Dict[str, int]  # unit/spell/landmark -> count
    runeterran_champions: List[str]


class LorDeckGenerator:
    # Runeterran champions
    RUNETERRAN_CHAMPIONS = {
        "Jhin": "followers with Skill",
        "Bard": "cards that plant Chimes",
        "Evelynn": "followers that have Husk synergy",
        "Jax": "multi-region Weaponmasters",
        "Kayn": "Equipment and cultist synergies",
        "Varus": "Equipment and cultist synergies",
        "Aatrox": "non-champion Darkin equipment",
        "Ryze": "burst/focus spells",
        "Elder Dragon": "Dragon followers",
        "Poro King": "cards with 'Poro' in name",
        "Neeko": "animal followers (bird/cat/dog/etc)"
    }
    
    def __init__(self, cards_data: Dict):
        """
        Initialize with cards data
        cards_data: The JSON structure you provided
        """
        self.all_cards = cards_data.get("cards", [])
        
        # Filter only collectible cards
        self.collectible_cards = [
            card for card in self.all_cards 
            if card.get("collectible", True)  # Assume collectible if not specified
        ]
        
        # Create card lookup by code
        self.cards_by_code = {
            card.get("cardCode"): card 
            for card in self.all_cards 
            if card.get("cardCode")
        }
        
        # Categorize cards
        self.champions = [c for c in self.collectible_cards if self._is_champion(c)]
        self.followers = [c for c in self.collectible_cards if self._is_follower(c)]
        self.spells = [c for c in self.collectible_cards if self._is_spell(c)]
        self.landmarks = [c for c in self.collectible_cards if self._is_landmark(c)]
        
        # Identify Runeterran champions
        self.runeterran_champions = [
            c for c in self.champions 
            if self._is_runeterran(c)
        ]
        
        self.normal_champions = [
            c for c in self.champions 
            if not self._is_runeterran(c)
        ]
        
    def _is_champion(self, card: Dict) -> bool:
        """Check if card is a champion"""
        return card.get("rarity", "").lower() == "champion" or \
               card.get("supertype", "").lower() == "champion"
    
    def _is_follower(self, card: Dict) -> bool:
        """Check if card is a follower (unit that's not a champion)"""
        card_type = card.get("type", "").lower()
        return card_type == "unit" and not self._is_champion(card)
    
    def _is_spell(self, card: Dict) -> bool:
        """Check if card is a spell"""
        return card.get("type", "").lower() == "spell"
    
    def _is_landmark(self, card: Dict) -> bool:
        """Check if card is a landmark"""
        return card.get("type", "").lower() == "landmark"
    
    def _is_runeterran(self, card: Dict) -> bool:
        """Check if champion is Runeterran"""
        # Runeterran champions have empty regionRef or special indicators
        region_ref = card.get("regionRef", "")
        regions = card.get("regions", [])
        
        # If regionRef is explicitly "Runeterra" or empty while being a champion
        return region_ref == "Runeterra" or \
               (not region_ref and "Runeterra" in regions) or \
               card.get("name") in self.RUNETERRAN_CHAMPIONS
    
    def _get_card_regions(self, card: Dict) -> List[str]:
        """Get all regions a card belongs to"""
        regions = card.get("regions", [])
        region_refs = card.get("regionRefs", [])
        
        # Combine both, preferring regionRefs if available
        return region_refs if region_refs else regions
    
    def _is_multi_region(self, card: Dict) -> bool:
        """Check if card belongs to multiple regions"""
        regions = self._get_card_regions(card)
        return len(regions) > 1
    
    def _card_matches_regions(self, card: Dict, deck_regions: List[str]) -> bool:
        """Check if card can be included based on deck's regions"""
        card_regions = self._get_card_regions(card)
        
        # Card can be included if ANY of its regions match deck regions
        return any(region in deck_regions for region in card_regions)
    
    def _get_mana_weight(self, cost: int, bias: str) -> float:
        """Get weight for card selection based on mana curve bias"""
        if bias == "aggro":
            # Prefer low cost (0-3)
            if cost <= 3:
                return 3.0
            elif cost <= 5:
                return 1.0
            else:
                return 0.3
        elif bias == "midrange":
            # Prefer mid cost (3-6)
            if 2 <= cost <= 6:
                return 2.0
            elif cost <= 2 or cost == 7:
                return 1.0
            else:
                return 0.5
        elif bias == "control":
            # Prefer higher costs, but not ignore early game
            if cost <= 2:
                return 1.0
            elif cost <= 4:
                return 1.5
            else:
                return 2.5
        else:
            # No bias - uniform distribution
            return 1.0
    
    def _select_regions(self, config: DeckConfig) -> tuple:
        """
        Select regions for the deck
        Returns: (regions_list, runeterran_champions_selected)
        """
        regions = []
        runeterran_selected = []
        
        # Decide if we use Runeterran champions
        if config.use_runeterran and self.runeterran_champions and random.random() < 0.3:
            # 30% chance to use Runeterran champion(s)
            num_runeterran = random.choice([1, 2])
            
            runeterran_selected = random.sample(self.runeterran_champions, 
                                               min(num_runeterran, len(self.runeterran_champions)))
            
            # Runeterran champions take up region slots
            remaining_slots = 2 - len(runeterran_selected)
            
            # Add normal regions for remaining slots
            if remaining_slots > 0:
                available_regions = list(set(
                    region 
                    for card in self.collectible_cards 
                    for region in self._get_card_regions(card)
                    if region and region != "Runeterra"
                ))
                
                regions = random.sample(available_regions, 
                                      min(remaining_slots, len(available_regions)))
        else:
            # Use 2 normal regions
            available_regions = list(set(
                region 
                for card in self.collectible_cards 
                for region in self._get_card_regions(card)
                if region and region != "Runeterra"
            ))
            
            regions = random.sample(available_regions, min(2, len(available_regions)))
        
        return regions, runeterran_selected
    
    def _build_deck_info(self, deck_cards: List[tuple], regions: List[str], 
                        runeterran_champs: List[Dict], lor_deck: LoRDeck) -> DeckInfo:
        """Build detailed information about the deck"""
        
        champion_count = 0
        champion_names = []
        mana_curve = {}
        card_types = {"champion": 0, "follower": 0, "spell": 0, "landmark": 0}
        
        for card, count in deck_cards:
            cost = card.get("cost", 0)
            mana_curve[str(cost)] = mana_curve.get(str(cost), 0) + count
            
            if self._is_champion(card):
                champion_count += count
                champion_names.append(f"{card.get('name')} (x{count})")
                card_types["champion"] += count
            elif self._is_follower(card):
                card_types["follower"] += count
            elif self._is_spell(card):
                card_types["spell"] += count
            elif self._is_landmark(card):
                card_types["landmark"] += count
        
        runeterran_names = [champ.get("name") for champ in runeterran_champs]
        
        return DeckInfo(
            deck_code=lor_deck.encode(),
            regions=regions,
            champion_count=champion_count,
            champion_names=champion_names,
            total_cards=sum(count for _, count in deck_cards),
            mana_curve=dict(sorted(mana_curve.items(), key=lambda x: int(x[0]))),
            card_types=card_types,
            runeterran_champions=runeterran_names
        )
    
    def decode_deck(self, deck_code: str) -> Dict:
        """Decode a deck code and return detailed information"""
        try:
            deck = LoRDeck.from_deckcode(deck_code)
            
            deck_cards = []
            regions = set()
            champion_count = 0
            champion_names = []
            mana_curve = {}
            card_types = {"champion": 0, "follower": 0, "spell": 0, "landmark": 0}
            runeterran_names = []
            
            for card_and_count in deck.cards:
                card_code = card_and_count.card_code
                count = card_and_count.count
                
                card = self.cards_by_code.get(card_code)
                if not card:
                    continue
                
                deck_cards.append({
                    "code": card_code,
                    "name": card.get("name", "Unknown"),
                    "count": count,
                    "cost": card.get("cost", 0),
                    "type": card.get("type", "Unknown")
                })
                
                # Add regions
                card_regions = self._get_card_regions(card)
                regions.update(card_regions)
                
                # Track mana curve
                cost = card.get("cost", 0)
                mana_curve[str(cost)] = mana_curve.get(str(cost), 0) + count
                
                # Track card types
                if self._is_champion(card):
                    champion_count += count
                    champion_names.append(f"{card.get('name')} (x{count})")
                    card_types["champion"] += count
                    
                    if self._is_runeterran(card):
                        runeterran_names.append(card.get("name"))
                elif self._is_follower(card):
                    card_types["follower"] += count
                elif self._is_spell(card):
                    card_types["spell"] += count
                elif self._is_landmark(card):
                    card_types["landmark"] += count
            
            return {
                "success": True,
                "deck_code": deck_code,
                "cards": deck_cards,
                "regions": list(regions),
                "champion_count": champion_count,
                "champion_names": champion_names,
                "total_cards": sum(c["count"] for c in deck_cards),
                "mana_curve": dict(sorted(mana_curve.items(), key=lambda x: int(x[0]))),
                "card_types": card_types,
                "runeterran_champions": runeterran_names
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e)
            }
    
    def generate_chaos_deck(self, config: Optional[DeckConfig] = None) -> DeckInfo:
        """
        Generate completely random but valid deck
        """
        if config is None:
            config = DeckConfig()
        
        # Select regions
        regions, runeterran_champs = self._select_regions(config)
        all_regions = regions.copy()
        
        # Build card pool
        valid_cards = []
        
        # Add cards that match our regions
        for card in self.collectible_cards:
            if self._card_matches_regions(card, all_regions):
                valid_cards.append(card)
        
        # If we have Runeterran champions, add them to deck first
        deck_cards = []
        champion_count = 0
        
        for champ in runeterran_champs:
            copies = random.randint(1, 3)
            deck_cards.append((champ, copies))
            champion_count += copies
        
        # Add random champions (respecting max 6 total)
        available_champions = [
            c for c in valid_cards 
            if self._is_champion(c) and c not in runeterran_champs
        ]
        
        while champion_count < config.max_champions and available_champions:
            champ = random.choice(available_champions)
            available_champions.remove(champ)
            
            max_copies = min(3, config.max_champions - champion_count)
            copies = random.randint(1, max_copies)
            
            deck_cards.append((champ, copies))
            champion_count += copies
        
        # Fill rest with random cards
        total_cards_count = sum(count for _, count in deck_cards)
        non_champions = [c for c in valid_cards if not self._is_champion(c)]
        
        while total_cards_count < config.total_cards and non_champions:
            card = random.choice(non_champions)
            copies = random.randint(1, min(3, config.total_cards - total_cards_count))
            
            deck_cards.append((card, copies))
            total_cards_count += copies
        
        # Convert to LoRDeck format
        lor_deck = self._build_lor_deck(deck_cards)
        
        return self._build_deck_info(deck_cards, regions, runeterran_champs, lor_deck)
    
    def generate_crafted_deck(self, config: Optional[DeckConfig] = None) -> DeckInfo:
        """
        Generate a more well-crafted deck with mana curve and balance
        """
        if config is None:
            config = DeckConfig(
                min_champions=2,
                max_champions=4,
                mana_curve_bias="midrange",
                prefer_three_copies=True,
                balance_spell_unit_ratio=True
            )
        
        # Select regions
        regions, runeterran_champs = self._select_regions(config)
        all_regions = regions.copy()
        
        # Build card pool
        valid_cards = []
        for card in self.collectible_cards:
            if self._card_matches_regions(card, all_regions):
                valid_cards.append(card)
        
        deck_cards = []
        total_cards_count = 0
        champion_count = 0
        
        # Add Runeterran champions
        for champ in runeterran_champs:
            copies = 3 if config.prefer_three_copies else random.randint(2, 3)
            deck_cards.append((champ, copies))
            champion_count += copies
            total_cards_count += copies
        
        # Add normal champions
        available_champions = [
            c for c in valid_cards 
            if self._is_champion(c) and c not in runeterran_champs
        ]
        
        target_champions = random.randint(
            max(config.min_champions, champion_count),
            min(config.max_champions, config.max_champions)
        )
        
        while champion_count < target_champions and available_champions:
            champ = random.choice(available_champions)
            available_champions.remove(champ)
            
            max_copies = min(3, target_champions - champion_count)
            copies = 3 if config.prefer_three_copies and max_copies >= 3 else max_copies
            
            deck_cards.append((champ, copies))
            champion_count += copies
            total_cards_count += copies
        
        # Fill with weighted selection based on mana curve
        non_champions = [c for c in valid_cards if not self._is_champion(c)]
        
        # Separate by type for balance
        followers = [c for c in non_champions if self._is_follower(c)]
        spells = [c for c in non_champions if self._is_spell(c)]
        landmarks = [c for c in non_champions if self._is_landmark(c)]
        
        # Target ratios (roughly)
        remaining_cards = config.total_cards - total_cards_count
        
        if config.balance_spell_unit_ratio:
            target_units = int(remaining_cards * 0.6)  # 60% units
            target_spells = int(remaining_cards * 0.35)  # 35% spells
            target_landmarks = remaining_cards - target_units - target_spells  # rest
        else:
            target_units = target_spells = target_landmarks = remaining_cards // 3
        
        # Add cards with mana curve weighting
        for card_pool, target_count in [(followers, target_units), 
                                         (spells, target_spells),
                                         (landmarks, target_landmarks)]:
            added = 0
            attempts = 0
            max_attempts = len(card_pool) * 3
            
            while added < target_count and card_pool and attempts < max_attempts:
                attempts += 1
                
                # Weight by mana cost
                if config.mana_curve_bias:
                    weights = [
                        self._get_mana_weight(c.get("cost", 0), config.mana_curve_bias)
                        for c in card_pool
                    ]
                    card = random.choices(card_pool, weights=weights, k=1)[0]
                else:
                    card = random.choice(card_pool)
                
                # Decide copies
                copies = 3 if config.prefer_three_copies else random.randint(1, 3)
                copies = min(copies, target_count - added, config.total_cards - total_cards_count)
                
                if copies > 0:
                    deck_cards.append((card, copies))
                    total_cards_count += copies
                    added += copies
                    card_pool.remove(card)
        
        # Fill any remaining slots randomly
        all_non_champs = [c for c in non_champions]
        while total_cards_count < config.total_cards and all_non_champs:
            card = random.choice(all_non_champs)
            all_non_champs.remove(card)
            
            copies = min(3, config.total_cards - total_cards_count)
            deck_cards.append((card, copies))
            total_cards_count += copies
        
        lor_deck = self._build_lor_deck(deck_cards)
        
        return self._build_deck_info(deck_cards, regions, runeterran_champs, lor_deck)
    
    def _build_lor_deck(self, deck_cards: List[tuple]) -> LoRDeck:
        """Convert our deck list to LoRDeck format"""
        cards_and_counts = []
        
        for card, count in deck_cards:
            card_code = card.get("cardCode")
            if card_code:
                cards_and_counts.append(
                    CardCodeAndCount(card_code=card_code, count=count)
                )
        
        return LoRDeck(cards=cards_and_counts)


# Global generator instance
generator = None

def init_generator(cards_path: str = "data.json"):
    """Initialize the generator with cards data"""
    global generator
    with open(cards_path, "r", encoding="utf-8") as f:
        cards_data = json.load(f)
    generator = LorDeckGenerator(cards_data)


# API Endpoints
@app.on_event("startup")
async def startup_event():
    """Initialize the generator on startup"""
    init_generator()

@app.get("/generate/chaos")
async def generate_chaos(
    min_champions: int = Query(0, ge=0, le=6, description="Minimum number of champions"),
    max_champions: int = Query(6, ge=0, le=6, description="Maximum number of champions"),
    use_runeterran: bool = Query(True, description="Allow Runeterran champions")
):
    """
    Generate a completely random but valid deck
    """
    if generator is None:
        return JSONResponse(
            status_code=500,
            content={"error": "Generator not initialized"}
        )
    
    config = DeckConfig(
        min_champions=min_champions,
        max_champions=max_champions,
        use_runeterran=use_runeterran
    )
    
    deck_info = generator.generate_chaos_deck(config)
    return asdict(deck_info)


@app.get("/generate/crafted")
async def generate_crafted(
    min_champions: int = Query(2, ge=0, le=6, description="Minimum number of champions"),
    max_champions: int = Query(4, ge=0, le=6, description="Maximum number of champions"),
    mana_curve: str = Query("midrange", regex="^(aggro|midrange|control)$", 
                           description="Mana curve bias: aggro, midrange, or control"),
    use_runeterran: bool = Query(True, description="Allow Runeterran champions"),
    prefer_three_copies: bool = Query(True, description="Prefer 3 copies of cards"),
    balance_ratio: bool = Query(True, description="Balance spell/unit ratio")
):
    """
    Generate a well-crafted deck with mana curve and balance
    """
    if generator is None:
        return JSONResponse(
            status_code=500,
            content={"error": "Generator not initialized"}
        )
    
    config = DeckConfig(
        min_champions=min_champions,
        max_champions=max_champions,
        mana_curve_bias=mana_curve,
        use_runeterran=use_runeterran,
        prefer_three_copies=prefer_three_copies,
        balance_spell_unit_ratio=balance_ratio
    )
    
    deck_info = generator.generate_crafted_deck(config)
    return asdict(deck_info)


@app.get("/decode")
async def decode_deck(
    deck_code: str = Query(..., description="Deck code to decode")
):
    """
    Decode a deck code and return detailed information
    """
    if generator is None:
        return JSONResponse(
            status_code=500,
            content={"error": "Generator not initialized"}
        )
    
    result = generator.decode_deck(deck_code)
    
    if not result.get("success"):
        return JSONResponse(
            status_code=400,
            content=result
        )
    
    return result


# uvicorn filename:app --reload
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
