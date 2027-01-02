#!/usr/bin/env python3
"""The lists of switches, end to end on this machine only (GitHub issue #136): made-up repos with a settings file and a list go through
the real GitHub connector into the local board, and what the board then says is compared with what the lists mean. Four projects:
one with every group and 12 left over, one with forgotten features, one without a list, and one whose list breaks on the second
run. Prints `SWITCHES PASS`. The board keeps them, to look at (`#/not-live`).

    bash .claude/skills/verify/board.sh start      # after `seed`, see .claude/skills/verify/SKILL.md
    python3 scripts/switches-demo.py"""
import importlib.util
import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location("not_live_demo", Path(__file__).with_name("not-live-demo.py"))
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)
from loopboard_connectors import cli  # noqa: E402

WIB = timezone(timedelta(hours=7))
NOW = datetime.fromtimestamp(demo.NOW, WIB)
SECRET = "made-up-secret-value"


def day(n: int) -> str:
    return (NOW + timedelta(days=n)).date().isoformat()


def at(n: int, clock: str) -> str:
    return f"{day(n)}T{clock}+07:00"


def sw(name, what, kind="feature", **more):
    return {"name": name, "what": what, "kind": kind, **more}


SHOP = {
    "GIFT_WRAP": sw("Gift wrap", "Offers to wrap the order, on the basket page.", since=day(-3), waits_for="The price of the paper",
                    next=at(1, "14:00"), next_is="You get the question about going live", task="SHOP-1"),
    "STORE_PICKUP": sw("Pick up in the store", "Lets a customer collect the order in one of the three stores.", since=day(-9),
                       waits_for="Your go, after the stores have counted their shelves", next=at(5, "10:00"), next_is="You get the question", task="SHOP-2"),
    "SIZE_HELP": sw("Help with sizes", "Asks two questions and names a size.", since=day(-6), waits_for="The result of the short order form test",
                    next=day(8), next_is="The agent checks and then asks you"),
    "OLD_ORDERS": sw("Order the same again", "Puts an earlier order back in the basket.", since=day(-30), waits_for="The new stock numbers",
                     next=at(-1, "09:00"), next_is="You get the question about going live"),
    "REVIEW_MAIL": sw("Mail that asks for a review", "Sends one mail a week after delivery.", since=day(-40)),
    "MAP_SEARCH": sw("Search on a map", "Shows which stores have it in stock.", since=day(-20), waits_for="The addresses of the new stores", task="SHOP-4"),
    "NIGHT_LOOK": sw("Dark colours at night", "Turns the shop dark after sunset.", since=day(-60), on_hold=True, waits_for="On hold by your choice: the photos look dull on black"),
    "FRAUD_CHECK": sw("Check for false orders", "Stops an order that looks false.", since=day(-4), on_values=["block"], waits_for="Two weeks of measuring",
                      next=at(12, "09:00"), next_is="The agent counts how many real orders it would have stopped"),
    "SHORT_FORM": sw("Short order form", "4 fields, against 9 today.", "test",
                     next=at(7, "14:00"), next_is="You get the question about keeping it",
                     test={"share": 50, "of": "new visitors", "start": at(-4, "00:00"), "result": at(7, "09:30")}),
    "PHOTO_FIRST": sw("Large photo first", "Opens with the photo, against the price today.", "test",
                      test={"share": 100, "of": "visitors from the newsletter", "start": at(0, "00:00"), "result": at(3, "10:00")}),
    "SPRING_SALE": sw("Spring prices", "Shows the spring prices in the whole shop.", starts=at(4, "00:00"), next_is="The first visitors see them"),
    "STOP_EXPRESS": sw("Delivery within a day", "Customers read that express is back soon.", "pause", since=day(-2), waits_for="The carrier's new contract",
                       next=at(2, "09:30"), next_is="The agent asks the carrier"),
    "STOP_CHAT": sw("Chat with the shop", "Turns the chat off.", "pause"),
    "NEW_BASKET": sw("New basket", "The basket on one page.", since=day(-50)), "QR_PAY": sw("Pay by QR code", "Pay with a phone.", since=day(-24)),
    "TEST_CHECKOUT": sw("Test: shorter checkout", "One page instead of three.", "test", cleanup="Ended: everyone gets the short one.", ended=day(-12),
                        careful="Don't just switch it off, that brings the old checkout back for everyone"),
    "TEST_HEADLINE": sw("Test: headline with a price", "The price in the headline.", "test", cleanup="A tie. Everyone keeps the old headline.", ended=day(-20)),
    "TEST_BANNER": sw("Test: banner for new customers", "A banner with a discount.", "test", cleanup="Lost. Nobody gets the banner.", ended=day(-25)),
    "TEST_STICKY": sw("Test: button that stays in sight", "The buy button stays at the bottom.", "test", cleanup="Won. Everyone gets it.", ended=day(-31)),
    "TEST_VIDEO": sw("Test: video of the product", "A short video in place of the second photo.", "test", cleanup="A tie. Everyone gets photos.", ended=day(-33)),
    "TEST_GUEST": sw("Test: order without an account", "No password asked.", "test", cleanup="Won. Everyone may order without one.", ended=day(-41)),
    "TEST_STARS": sw("Test: stars in the list", "The rating under each product.", "test", cleanup="A tie. Everyone sees the stars.", ended=day(-44)),
    "TEST_CHIPS": sw("Test: filters as buttons", "Buttons above the list.", "test", cleanup="Lost. Everyone keeps the menu.", ended=day(-52)),
    "COUPON_V1": sw("First version of coupons", "Coupons by mail.", cleanup="Replaced by the coupons in the basket."),
    "IMAGE_CHECK": sw("Second check of photos", "Refused blurred photos.", cleanup="Stopped: it refused too many good ones.", ended=day(-15)),
    "LOYALTY": sw("Loyalty points", "Points on the receipt.", cleanup="You decided against it.", ended=day(-8), pull=42),
    "OLD_SEARCH": sw("The search from before", "Search by exact word only.", cleanup="Probably not used any more.", next=at(1, "13:00"), next_is="The agent checks it"),
}
SHOP_VARS = '''{
  // The shop. "GIFT_WRAP": "on" in a comment means nothing.
  "name": "shop",
  "vars": {
    "GIFT_WRAP": "off", "STORE_PICKUP": "", "SIZE_HELP": "false", "OLD_ORDERS": "0", /* REVIEW_MAIL is missing, so off */
    "FRAUD_CHECK": "shadow", // measures only
    "SHORT_FORM": "on", "PHOTO_FIRST": "on", "SPRING_SALE": "on", "STOP_EXPRESS": "on", "STOP_CHAT": "off", "NEW_BASKET": "on", "QR_PAY": "on",
    "TEST_CHECKOUT": "on", "TEST_STICKY": "on", "TEST_GUEST": "on",
    "API_KEY_HINT": "%s", "DELIVERY_PRICE": "49.99-eur",
  },
  "env": {"staging": {"vars": {"GIFT_WRAP": "on"}}},
}''' % SECRET
BOOKS = {
    "AUTO_MATCH": sw("Match payments by itself", "Finds the invoice that belongs to a payment.", since=day(-70), task="BOOKS-3"),
    "SECOND_CURRENCY": sw("A second currency", "Invoices in dollars.", since=day(-33)),
    "YEAR_REPORT": sw("Report for the whole year", "All months on one page.", since=day(-5), waits_for="The figures of December", next=at(6, "09:00"), next_is="The agent compares the figures"),
}
NEWS = {"SHORT_MAIL": sw("Shorter mail", "Three stories, against eight today.", "test", test={"share": 20, "of": "readers", "start": day(-3), "result": day(9)}),
        "DAY_CHOICE": sw("Choose the day", "Readers choose when the mail comes.", since=day(-2), waits_for="The short mail test", next=at(9, "15:00"), next_is="You get the question")}


def put(gh, entries, values, branches=("main", "development")):
    for b in branches:
        if b in gh.branches:
            gh.files[b, "switches.json"] = entries if isinstance(entries, str) else json.dumps({"version": 1, "switches": entries, "not_features": ["DELIVERY_PRICE"]})
    gh.files["main", "wrangler.jsonc"] = values if isinstance(values, str) else json.dumps({"vars": values})


def sync(gits, key, folder, now) -> None:
    config = folder / "config.toml"
    names = {"example/shop": "SHOP", "example/books": "BOOKS", "example/law": "LAW", "example/news": "NEWS"}
    config.write_text(f'[loopboard]\nurl = "{demo.URL}"\ntoken_env = "LB"\n[general]\nhuman = "owner"\n[github]\ntoken_env = "GH"\nnot_live = true\nchange_scope = true\n'
                      'labels = true\nswitches = true\n[github.switch_lists]\n' + "".join(f'"{r}" = {{ settings = "wrangler.jsonc", list = "switches.json" }}\n' for r in names)
                      + "[github.repos]\n" + "".join(f'"{r}" = "{p}"\n' for r, p in names.items())
                      + "[github.live_branches]\n" + "".join(f'"{r}" = ["main"]\n' for r in names))

    def fetch(url):
        return next(gh for repo, gh in gits.items() if f"/repos/{repo}/" in url)(url)
    if code := cli.main(["sync", "github", "--config", str(config)], env={"LB": key, "GH": "none"}, fetch_json=fetch, graphql=demo.graphql(gits), now=now):
        raise SystemExit(f"the connector failed ({code})")
    for repo, gh in gits.items():
        if (n := sum("/contents/" in u for u in gh.calls)) > 3:
            raise SystemExit(f"SWITCHES FAIL: {n} calls for the switches of {repo}")
        gh.calls.clear()


def same(what, got, want) -> None:
    if got != want:
        raise SystemExit(f"SWITCHES FAIL: {what}\n  got  {got}\n  want {want}")


def page(key):
    return demo.api(f"/api/not-live?project={key}")["projects"][0]["switches"]


def keys(s, group):
    return [r["key"] for r in s["rows"] if r["group"] == group]


def main() -> None:
    demo.prepare()
    for project, last, text in (("SHOP", 4, "Show stock on a map"), ("BOOKS", 3, "Match payments with invoices")):
        if f'"{project}-{last}"' not in json.dumps(demo.api(f"/api/projects/{project}/tasks")):
            demo.api(f"/api/projects/{project}/tasks", {"summary": text, "description": "Made-up work.", "done_when": "It is built.", "goal": "Customers can use it", "owner": "coder",
                                                        "waiting_on": "agent:coder", "no_epic": True})
            demo.api(f"/api/tasks/{project}-{last}/status", {"status": "done"})
    gits = {gh.repo: gh for gh in (demo.shop(), demo.books(), demo.law(), demo.news())}
    shop, books, news = (gits[f"example/{n}"] for n in ("shop", "books", "news"))
    put(shop, {**SHOP, "GIFT_WRAP": {**SHOP["GIFT_WRAP"], "next": day(-5)}}, SHOP_VARS, ["main"])  # the live branch has an older date
    put(shop, {**SHOP, "NOT_RELEASED": sw("Not released", "Only on development.")}, SHOP_VARS, ["development"])
    put(books, BOOKS, {})
    put(news, NEWS, {"SHORT_MAIL": "on"})
    key = demo.token()
    with tempfile.TemporaryDirectory() as t:
        sync(gits, key, Path(t), demo.NOW)
        before = page("NEWS")
        put(news, '{\n  "version": 1,\n  "switches": {,}\n}', {"SHORT_MAIL": "off"})
        sync(gits, key, Path(t), demo.NOW)
    s = page("SHOP")
    same("stopped", keys(s, "stopped"), ["STOP_EXPRESS"])
    same("switched off", keys(s, "off"), ["OLD_ORDERS", "GIFT_WRAP", "STORE_PICKUP", "SIZE_HELP", "FRAUD_CHECK", "REVIEW_MAIL", "MAP_SEARCH", "NIGHT_LOOK"])
    same("tests", keys(s, "testing"), ["PHOTO_FIRST", "SHORT_FORM"])
    same("starts", keys(s, "starts"), ["SPRING_SALE"])
    same("left over", (len(keys(s, "cleanup")), keys(s, "cleanup")[0]), (12, "TEST_CHECKOUT"))
    same("counted only", (s["on"], s["others_on"]), (2, 1))
    same("red", ({r["key"] for r in s["rows"] if r["late"]}, {r["key"] for r in s["rows"] if r["forgotten"]}, {r["key"] for r in s["rows"] if r["task_closed"]}),
         ({"OLD_ORDERS"}, {"REVIEW_MAIL"}, {"MAP_SEARCH"}))
    same("next for him", (s["yours"]["name"], [o["name"] for o in s["overdue"]]), ("Gift wrap", ["Order the same again"]))
    b = page("BOOKS")
    same("forgotten", (b["forgotten"], b["yours"]), (2, None))
    same("no list", page("LAW"), None)
    n = page("NEWS")
    same("a list that broke", (n["rows"], n["lists"][0]["state"], n["lists"][0]["read_at"]), (before["rows"], "failed", before["lists"][0]["read_at"]))
    with sqlite3.connect(demo.database(), timeout=20) as con:
        said = json.dumps(con.execute("select * from switch_lists").fetchall()) + json.dumps(con.execute("select * from source_runs").fetchall())
    for word in (SECRET, "API_KEY_HINT", "DELIVERY_PRICE", "49.99-eur", "shadow", "NOT_RELEASED"):
        if word in said:
            raise SystemExit(f"SWITCHES FAIL: {word} reached the board")
    print("SWITCHES PASS")


if __name__ == "__main__":
    sys.exit(main())
