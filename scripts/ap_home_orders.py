"""Apply project fixes to OK-AP home-order scanning and batch confirmation."""

from dataclasses import dataclass, replace
from types import MethodType

import cv2
import numpy as np

from src.data.page import PageNotFoundError
from src.tasks.home_orders import interface as native_interface
from src.tasks.home_orders.interface import Card, OrderReadError, badge_tier, clean, crop, item_name, ratio


_FIRST_COLUMN = 0.413
_COLUMN_WIDTH = 0.158
_BOARD_REGION = (0.323, 0.145, 0.967, 0.856)
_AMOUNT_ROW_TOLERANCE = 0.016
_TIERS = ("normal", "intermediate", "advanced")


@dataclass(frozen=True)
class OrderCard(Card):
    material_totals: tuple[int, ...]

    def same_order(self, other):
        return (
            super().same_order(other)
            and self.material_totals == getattr(other, "material_totals", (other.total,))
        )


def _material_rows(words):
    """Group material counters by column and vertical position within the card grid."""
    columns = [[] for _ in range(4)]
    for label, x, y in words:
        amount = ratio(label)
        column = round((x - _FIRST_COLUMN) / _COLUMN_WIDTH)
        if amount and 0 <= column < len(columns):
            columns[column].append((x, y, amount))

    for column, counters in enumerate(columns):
        rows = []
        for counter in sorted(counters, key=lambda entry: entry[1]):
            if not rows or counter[1] - rows[-1][0][1] > _AMOUNT_ROW_TOLERANCE:
                rows.append([])
            rows[-1].append(counter)
        for row in rows:
            yield column, sorted(row, key=lambda entry: entry[0])


def _cards(task, frame, step):
    words = task._words(frame, _BOARD_REGION)
    cards = []
    for column, materials in _material_rows(words):
        center = _FIRST_COLUMN + column * _COLUMN_WIDTH
        count_y = sum(entry[1] for entry in materials) / len(materials)
        badge_y = count_y - 0.164
        button_y = count_y + 0.081
        if badge_y - 0.009 < _BOARD_REGION[1] or button_y + 0.007 > _BOARD_REGION[3]:
            continue

        # A single off-center counter can be one half of a multi-material card.
        if len(materials) == 1 and abs(materials[0][0] - center) > 0.022:
            continue

        column_words = sorted(
            (entry for entry in words if abs(entry[1] - center) < 0.072),
            key=lambda entry: entry[1],
        )
        label = clean("".join(text for text, _, y in column_words if abs(y - badge_y) < 0.014))
        printed = next((tier for tier in _TIERS if task._matches(tier, label)), None)
        color = badge_tier(frame, center - 0.005, badge_y)
        if printed and color and printed != color:
            continue
        tier = printed or color
        title = item_name("".join(text for text, _, y in column_words if 0.019 < y - badge_y < 0.044))
        if not tier or not title:
            continue

        button = crop(frame, center - 0.046, button_y - 0.009, center - 0.028, button_y + 0.009)
        hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
        gold = ((hsv[:, :, 0] > 12) & (hsv[:, :, 0] < 37) & (hsv[:, :, 1] > 82)).mean() > 0.55
        amounts = [entry[2] for entry in materials]
        ready = gold and all(have.isdecimal() and int(have) >= total for have, total in amounts)
        totals = tuple(total for _, total in amounts)
        card_x = materials[0][0] if len(materials) == 1 else center
        cards.append(OrderCard(title, tier, column, totals[0], bool(ready), card_x,
                               count_y - 0.037, button_y, step, totals))
    return cards


def _board_views(task, wheel_step=6):
    task._board()
    task.scroll_relative(0.665, 0.50, 60, after_sleep=0.5)
    previous = None
    unchanged = 0
    for step, frame in enumerate(task.loop(65, raise_if_time_out=False)):
        if not task._on_board(frame):
            raise OrderReadError("Left the order board while reading cards")
        field = cv2.resize(crop(frame, 0.325, 0.15, 0.962, 0.853), (180, 80),
                           interpolation=cv2.INTER_AREA)
        if previous is not None and cv2.absdiff(previous, field).mean() < 1.0:
            unchanged += 1
            if unchanged >= 3:
                return
        else:
            unchanged = 0
        yield frame, task._cards(frame, step)
        previous = field
        task.scroll_relative(0.665, 0.50, -wheel_step, after_sleep=0.42)
    raise OrderReadError("Order board did not reach the bottom")


def _scan_board(task):
    for wheel_step in (6, 3):
        cards = []
        previous = []
        total = None
        for frame, visible in task._board_views(wheel_step):
            if total is None:
                total = task._board_count(frame)
            for card in visible:
                if not any(card.same_order(old) and -0.025 <= old.y - card.y < 0.37 for old in previous):
                    cards.append(card)
            if len(cards) == total:
                task.log_info(f"Order board read: {len(cards)}/{total} cards")
                return cards
            previous = visible
        task.log_warning(f"Order board read: {len(cards)}/{total} cards at wheel step {wheel_step}")
    raise OrderReadError(f"Read {len(cards)} of {total} order cards")


def _is_order_workshop(frame):
    if frame is None:
        return False
    # The countdown grows into the old probe point when the batch gets larger.
    # Check the dark button background around the countdown as an area.
    countdown = crop(frame, 0.665, 0.832, 0.749, 0.853)
    level = native_interface._level
    return (
        (countdown.max(axis=2) < 115).mean() > 0.55
        and level(frame, 0.827, 0.852) < 110
        and level(frame, 0.625, 0.165) > 170
        and level(frame, 0.636, 0.736) > 155
        and level(frame, 0.720, 0.774) > 166
    )


def _verified_unit_costs(units, sample, quantity):
    if len(units) != len(sample):
        return None

    resolved = []
    for unit, observed in zip(units, sample, strict=True):
        if observed.cost is None or observed.cost % quantity:
            return None
        cost = observed.cost // quantity
        if not cost or abs(unit.x - observed.x) > 0.035 or abs(unit.y - observed.y) > 0.035:
            return None
        if unit.cost is not None:
            if unit.cost != cost:
                return None
            resolved.append(unit)
            continue

        stock = observed.displayed_stock.replace(",", "")
        if not stock.isdecimal():
            return None
        # OCR may drop the separator or read its diagonal as the digit 1.
        if unit.merged not in (f"{stock}{cost}", f"{stock}1{cost}"):
            return None
        resolved.append(replace(unit, cost=cost, displayed_stock=stock, merged=""))
    return resolved


def _unit_ingredients(task, read_one):
    units = read_one()
    if all(unit.cost is not None for unit in units):
        return units

    # Read a preview at a second quantity, then restore one unit before the caller
    # inspects the materials. This never presses the production button.
    task.click(0.765, 0.770)
    for digit in "10":
        task.send_key(digit)
    task.send_key("enter")
    try:
        for frame in task.loop(6, raise_if_time_out=False):
            quantity = task._quantity(frame) if _is_order_workshop(frame) else None
            if quantity is not None and 2 <= quantity <= 10:
                try:
                    resolved = _verified_unit_costs(units, task._ingredients(frame), quantity)
                except OrderReadError:
                    resolved = None
                if resolved:
                    task.log_info(f"Verified ambiguous recipe costs using preview quantity {quantity}")
                    return resolved
            task.sleep(0.15)
        raise OrderReadError("Could not verify ambiguous unit material quantities against a batch preview")
    finally:
        task.click(0.665, 0.770)
        task._wait_view(
            lambda frame: _is_order_workshop(frame) and task._quantity(frame) == 1,
            "one recipe unit after verifying material quantities",
        )


def _return_to_order_board(task, navigate):
    for attempt in range(3):
        try:
            return navigate()
        except PageNotFoundError:
            if attempt == 2:
                raise
            # Leaving a nested workshop may show a transition or its parent recipe first.
            task.sleep(0.6)


def _split_visible_ratio(task, number):
    """Read the numbers separately when OCR merges a visible slash into a digit."""
    gray = cv2.cvtColor(number, cv2.COLOR_BGR2GRAY)
    if np.median(gray) < 128:
        gray = cv2.bitwise_not(gray)
    height, width = gray.shape
    contrast = (gray < 145).astype(np.uint8)
    _, labels, components, _ = cv2.connectedComponentsWithStats(contrast)
    separators = []
    for index, (x, y, w, h, area) in enumerate(components[1:], 1):
        if not (0.26 * height <= h <= 0.65 * height and 0.20 <= w / h <= 0.70):
            continue
        if not 0.22 * width < x < 0.82 * width:
            continue
        ys, xs = np.where(labels == index)
        slope, intercept = np.polyfit(ys, xs, 1)
        deviation = np.sqrt(np.mean((xs - (slope * ys + intercept)) ** 2))
        if -0.70 <= slope <= -0.18 and deviation < h * 0.075:
            separators.append((x, y, w, h))
    if len(separators) != 1:
        return None

    x, y, w, h = separators[0]
    # The queue shows the completed count in a larger font than "/total".
    # Use the glyph baseline so the two sizes can still belong to one ratio.
    aligned = [
        c for c in components[1:]
        if abs((c[1] + c[3]) - (y + h)) <= 5 and 0.55 * h <= c[3] <= 1.8 * h
    ]
    left = [c for c in aligned if c[0] + c[2] <= x]
    right = [c for c in aligned if c[0] >= x + w]
    if not left or not right:
        return None

    parts = []
    for group in (left, right):
        start = max(0, min(c[0] for c in group) - 2)
        end = min(width, max(c[0] + c[2] for c in group) + 2)
        digits = (1 - contrast[max(0, y - 4):y + h + 4, start:end]) * 255
        digits = cv2.resize(digits, None, fx=4, fy=4, interpolation=cv2.INTER_LINEAR)
        padded = cv2.copyMakeBorder(digits, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        pieces = sorted(task.ocr(frame=cv2.cvtColor(padded, cv2.COLOR_GRAY2BGR), threshold=0.35),
                        key=lambda part: part.x)
        parts.append(clean("".join(part.name for part in pieces)))
    value = "/".join(parts)
    return value if ratio(value) else None


def _enlarged_ratio(task, number):
    for scale in (3, 4):
        enlarged = cv2.resize(number, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        pieces = sorted(task.ocr(frame=enlarged, threshold=0.35), key=lambda part: part.x)
        candidates = ["".join(part.name for part in pieces), *(part.name for part in pieces)]
        for candidate in candidates:
            text = clean(candidate).replace("⁄", "/").replace("∕", "/")
            if ratio(text):
                return text
    return _split_visible_ratio(task, number)


def _ingredient_words(task, frame, words):
    observed = list(words)
    for x, y in ((0.676, 0.334), (0.703, 0.430), (0.777, 0.457), (0.840, 0.450)):
        baseline = y + 0.039
        nearby = [text for text, xx, yy in words if abs(xx - x) < 0.033 and abs(yy - baseline) < 0.024]
        if not nearby or any(ratio(text) for text in nearby):
            continue
        number = crop(frame, x - 0.039, baseline - 0.020, x + 0.039, baseline + 0.020)
        if text := _enlarged_ratio(task, number):
            observed.append((text, x, baseline))
    return observed


def _inventory_words(task, frame, region, words):
    value = "".join(text for text, _, _ in words).replace(",", "")
    if value.isdecimal():
        return words

    gray = cv2.cvtColor(crop(frame, *region), cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
    points = cv2.findNonZero(mask)
    if points is None:
        return words
    x, y, width, height = cv2.boundingRect(points)
    digits = cv2.bitwise_not(mask[y:y + height, x:x + width])
    digits = cv2.resize(digits, None, fx=4, fy=4, interpolation=cv2.INTER_LINEAR)
    digits = cv2.copyMakeBorder(digits, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    pieces = task.ocr(frame=cv2.cvtColor(digits, cv2.COLOR_GRAY2BGR), threshold=0.35)
    value = "".join(part.name for part in sorted(pieces, key=lambda part: part.x)).replace(",", "")
    return [(value, (region[0] + region[2]) / 2, (region[1] + region[3]) / 2)] if value.isdecimal() else words


def _order_words(task, read_words, frame, region):
    words = read_words(frame, region)
    if frame is not None and tuple(region) == (0.202, 0.329, 0.337, 0.359):
        return _inventory_words(task, frame, region, words)
    if frame is not None and tuple(region) == (0.643, 0.343, 0.877, 0.533):
        return _ingredient_words(task, frame, words)
    if frame is None or tuple(region) != (0.149, 0.500, 0.237, 0.874):
        return words

    queue_numbers = list(words)
    for index in range(4):
        y = 0.540 + index * 0.092
        if any(abs(yy - y) < 0.028 and ratio(text) for text, _, yy in words):
            continue
        number = crop(frame, 0.149, y - 0.021, 0.207, y + 0.022)
        hsv = cv2.cvtColor(number, cv2.COLOR_BGR2HSV)
        gold = (hsv[:, :, 0] < 43) & (hsv[:, :, 1] > 50) & (hsv[:, :, 2] > 152)
        if gold.mean() <= 0.018:
            continue
        text = _enlarged_ratio(task, number)
        amount = ratio(text) if text else None
        if amount and amount[0].isdecimal() and int(amount[0]) <= amount[1]:
            queue_numbers.append((text, 0.178, y))
    return queue_numbers


def _read_order_queue(task, read_queue, frame):
    for attempt in range(5):
        try:
            return read_queue(frame)
        except OrderReadError:
            if attempt == 4 or not _is_order_workshop(frame):
                raise
            task.sleep(0.25)
            frame = task.next_frame()


def install_home_order_fixes(task):
    """Apply the board reader and workshop checks to the current OK-AP worker."""
    native_interface.is_workshop = _is_order_workshop
    read_catalog = task._read_catalog
    read_one = task._unit_ingredients
    navigate = task._board
    read_words = task._words
    read_queue = task._queue

    def read_single_material_catalog(cards):
        eligible = []
        for card in cards:
            if len(card.material_totals) == 1:
                eligible.append(card)
            elif card.tier != "normal":
                task.log_info(f"Deferred multi-material order: {card.title} {card.material_totals}")
        return read_catalog(eligible)

    task._words = lambda frame, region: _order_words(task, read_words, frame, region)
    task._queue = lambda frame: _read_order_queue(task, read_queue, frame)
    task._cards = MethodType(_cards, task)
    task._board_views = MethodType(_board_views, task)
    task._scan_board = MethodType(_scan_board, task)
    task._board = lambda: _return_to_order_board(task, navigate)
    task._read_catalog = read_single_material_catalog
    task._unit_ingredients = lambda: _unit_ingredients(task, read_one)
