"""Keep the Flow's mill task on OK-AP's current inventory and workshop APIs."""

from collections import deque

from ok import WaitFailedException
from src.core.base_game_task import BaseGameTask
from src.data.feature_list import FeatureList
from src.data.home_buildings import HomeBuilding
from src.data.home_orders import FOOD_PRIORITIES, TERMINAL_RECIPES
from src.data.home_recipes import HOME_RECIPES
from src.home.buildings import BuildingNavigator
from src.home.harvest import claim_home
from src.home.inventory import HomeInventory
from src.home.planner import Batch
from src.home.production import QUEUE_CAPACITY, QUEUE_CLAIM_BOX, QUEUE_SLOT_CENTERS, ProductionPanel
from src.home.workshop import Workshop


PRODUCTS = (
    ("生产·盐", "salt"),
    ("生产·金麦面粉", "wheat_flour"),
    ("生产·新月薯泥", "moon_potato_mash"),
    ("生产·狼椒粉", "wolf_pepper_powder"),
    ("生产·红茄酱", "tomato_sauce"),
    ("生产·玉米粉", "corn_flour"),
    ("生产·派派粉", "pie_flour"),
)
MIN_BATCH = 2
MAX_BATCH = 100
PRIORITY_ITEMS = {
    (TERMINAL_RECIPES[item].recipe_id, priority): item
    for item, priority in FOOD_PRIORITIES.items()
}


def mill_batch(recipe, stock, high_quality):
    slot, = recipe.ingredients
    priority = "high" if high_quality else "low"
    item = PRIORITY_ITEMS.get((recipe.recipe_id, priority), recipe.products[0].item.item_id)
    options = sorted(slot.options, key=lambda option: option.grade or 0, reverse=high_quality)
    for option in options:
        ingredient = option.item.item_id
        quantity = min(MAX_BATCH, stock.get(ingredient, 0) // option.count)
        if quantity >= MIN_BATCH:
            return Batch(item, quantity, ((ingredient, option.count),))
    return None


class MillClaimUnconfirmed(WaitFailedException):
    """The mill did not show a confirmed result after claiming."""


class HomeMillTask(BaseGameTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "磨坊生产"
        self.description = "领取磨坊成品，并按选择的配方排产。开启循环后会等队列清空且无可排批次。"
        self.default_config = {label: True for label, _ in PRODUCTS}
        self.default_config.update({
            "优先高品质食材": False,
            "先执行家园每日收菜": True,
            "循环执行": False,
            "循环间隔(秒)": 0,
        })
        self.config_description = {
            **{label: "允许排产此配方。一批至少 2 份。" for label, _ in PRODUCTS},
            "优先高品质食材": "按品质从高到低选择能做一批的原料。关闭时从低到高。",
            "先执行家园每日收菜": "开始排产前领取家园产出。",
            "循环执行": "领取成品后继续补排，直到队列清空且原料不足以下一批。",
            "循环间隔(秒)": "填 0 时每 3 秒检查队列。填正数时按指定秒数检查。",
        }
        self.config_type = {"循环间隔(秒)": {"min": 0}}

    def _open_mill(self, nav):
        nav.ensure_list()
        for _ in range(nav.MAX_SCROLLS):
            if nav.scroll(down=False):
                break
        for _ in range(nav.MAX_SCROLLS):
            if cards := nav.cards(HomeBuilding.MILL):
                nav.open(HomeBuilding.MILL, next(iter(cards.values())))
                return
            if nav.scroll(down=True):
                break
        raise WaitFailedException("未在生产建筑列表中找到磨坊。")

    def _collect(self, panel, frame, free):
        region = self.box_of_screen(*QUEUE_CLAIM_BOX)
        claim = self.find_one(FeatureList.home_hatch_collect, box=region, frame=frame)
        if not claim:
            return False
        y = claim.center()[1] / self.height
        slot = min(range(QUEUE_CAPACITY), key=lambda index: abs(QUEUE_SLOT_CENTERS[index] - y))
        initial_quantity = panel.slot_quantity(frame, slot)
        for _ in range(2):
            self.click_box(claim, down_time=0.12, after_sleep=0.8)
            previous = None
            for current in self.loop(6, raise_if_time_out=False):
                if current is None or not panel.on_building(current):
                    previous = None
                    continue
                frame = current
                after = panel.count_idle_slots(frame)
                evidence = None
                if after is not None and after > free:
                    evidence = f"空位 {free} → {after}"
                elif after == free and initial_quantity is not None and not self.find_one(
                    FeatureList.home_hatch_collect, box=region, frame=frame
                ):
                    # The running batch can release finished units without freeing its slot.
                    remaining = panel.slot_quantity(frame, slot)
                    if remaining is not None and remaining < initial_quantity:
                        evidence = f"本槽剩余 {initial_quantity} → {remaining}"
                if evidence is not None and evidence == previous:
                    self.log_info(f"磨坊领取已确认，{evidence}")
                    return True
                previous = evidence
                self.sleep(0.15)
            claim = self.find_one(FeatureList.home_hatch_collect, box=region, frame=frame)
            if not claim:
                break
        raise MillClaimUnconfirmed("未核实磨坊成品领取结果。")

    def run(self):
        recipes = deque(HOME_RECIPES[key] for label, key in PRODUCTS if self.config.get(label, True))
        high_quality = self.config.get("优先高品质食材", False)
        repeat = self.config.get("循环执行", False)
        interval = max(0, self.config_int("循环间隔(秒)"))
        if self.config.get("先执行家园每日收菜", True):
            claim_home(self)
        ingredients = {option.item.item_id for recipe in recipes for option in recipe.ingredients[0].options}
        stock = HomeInventory(self).scan(ingredients)
        nav = BuildingNavigator(self)
        self._open_mill(nav)
        panel = ProductionPanel(nav, HomeBuilding.MILL)
        workshop = Workshop(panel)
        queued = 0
        reopened = False

        for _ in self.loop(float("inf"), yield_frame=False):
            frame, free = panel.read_queue("磨坊空位")
            try:
                collected = self._collect(panel, frame, free)
            except MillClaimUnconfirmed:
                if reopened:
                    raise
                self.log_warning("磨坊领取未确认，重新打开磨坊后再读队列。")
                nav.close()
                self._open_mill(nav)
                reopened = True
                continue
            reopened = False
            if collected:
                continue
            if free:
                for _ in range(len(recipes)):
                    recipe = recipes[0]
                    recipes.rotate(-1)
                    if batch := mill_batch(recipe, stock, high_quality):
                        running = workshop.enqueue(batch)
                        if running is not None:
                            ingredient, cost = running.batch.inputs[0]
                            stock[ingredient] -= running.batch.quantity * cost
                            queued += 1
                            self.info_set("已排产", queued)
                        break
                else:
                    if not repeat or free == QUEUE_CAPACITY:
                        break
                    self.sleep(interval or 3)
                continue
            if not repeat:
                break
            self.sleep(interval or 3)

        nav.close()
        nav.leave_list()
