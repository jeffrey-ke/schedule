"""The Shortcut that puts the schedule in the iPhone's Calendar (phone/shortcut.py), run here on an invented calendar by a stand-in
for the Shortcuts app that knows only the steps it uses. The real app is the only proof that its file is right: see DESIGN.md."""
import plistlib
import re
import sys

import pytest

import conftest

sys.path.insert(0, str(conftest.ROOT / "phone"))
import shortcut  # noqa: E402

TEXT = "2026-12-14 00:00@2027-12-14 00:00\n2026-12-14 16:45@2026-12-14 18:15@judo\n2026-12-15 19:00@2026-12-15 20:00@call, then tea & cake"
MINE = {"title": "judo", "start": "2026-12-14 17:00", "end": "2026-12-14 18:00", "notes": "bring the blue belt"}


class Shortcuts:
    def __init__(self, calendar, find="as asked"):
        self.calendar, self.find, self.confirmed = calendar, find, []

    def run(self, text):
        self.out, self.vars, self.input = {}, {}, text
        self.block(plistlib.loads(shortcut.plist())["WFWorkflowActions"])

    def value(self, v):
        """What a parameter holds: itself, or what it refers to."""
        if not isinstance(v, dict):
            return v
        if v.get("Type") == "Variable" and "Variable" in v:
            return self.value(v["Variable"])
        if v["WFSerializationType"] == "WFTextTokenString":
            parts = v["Value"]["attachmentsByRange"]
            return re.sub("\ufffc", lambda m: self.one(self.refer(parts[f"{{{m.start()}, 1}}"])), v["Value"]["string"])
        assert v["WFSerializationType"] == "WFTextTokenAttachment"
        return self.refer(v["Value"])

    def refer(self, r):
        found = {"ActionOutput": lambda: self.out[r["OutputUUID"]], "ExtensionInput": lambda: self.input,
                 "Variable": lambda: self.vars.get(r["VariableName"], [])}[r["Type"]]()
        for a in r.get("Aggrandizements", []):
            if a["Type"] == "WFPropertyVariableAggrandizement":
                found = found[a["PropertyName"].lower()]
        return found

    @staticmethod
    def one(v):
        [v] = v if isinstance(v, list) else [v]
        return v

    def block(self, actions):
        i = 0
        while i < len(actions):
            name, p = actions[i]["WFWorkflowActionIdentifier"].removeprefix("is.workflow.actions."), actions[i]["WFWorkflowActionParameters"]
            if "GroupingIdentifier" in p:
                end = next(j for j in range(i + 1, len(actions))
                           if actions[j]["WFWorkflowActionParameters"].get("GroupingIdentifier") == p["GroupingIdentifier"])
                getattr(self, name.replace(".", "_"))(p, actions[i + 1:end])
                i = end
            else:
                self.out[p["UUID"]] = getattr(self, name.replace(".", "_"))(p)
            i += 1

    def repeat_each(self, p, inside):
        for n, item in enumerate(self.value(p["WFInput"]), 1):
            self.vars |= {"Repeat Item": item, "Repeat Index": n}
            self.block(inside)

    def conditional(self, p, inside):
        v = self.value(p["WFInput"])
        if {99: lambda: p["WFConditionalActionString"] in (v or ""), 100: lambda: bool(v), 2: lambda: v > float(p["WFNumberValue"])}[p["WFCondition"]]():
            self.block(inside)

    def text_split(self, p):
        return self.one(self.value(p["text"])).split("\n" if p["WFTextSeparator"] == "New Lines" else p["WFTextCustomSeparator"])

    def getitemfromlist(self, p):
        assert p["WFItemSpecifier"] == "Item At Index"
        return self.value(p["WFInput"])[int(p["WFItemIndex"]) - 1]

    def detect_date(self, p):
        return self.value(p["WFInput"])

    def filter_calendarevents(self, p):
        f = p["WFContentItemFilter"]["Value"]
        rows = f["WFActionParameterFilterTemplates"]
        assert f["WFActionParameterFilterPrefix"] == 1  # all of them
        # Without a row like this the app looks for the next 7 days' events instead, whatever the other rows say
        assert any(r["Property"] == "Start Date" and r["Operator"] == 1003 and r["Bounded"] for r in rows)
        if self.find == "everything":
            return list(self.calendar)
        fits = {("Start Date", 1003): lambda e, v: self.value(v["Date"]) <= e["start"] <= self.value(v["AnotherDate"]),
                ("Notes", 99): lambda e, v: v["String"] in e["notes"]}
        return [e for e in self.calendar if all(fits[r["Property"], r["Operator"]](e, r["Values"]) for r in rows)]

    def appendvariable(self, p):
        self.vars.setdefault(p["WFVariableName"], []).append(self.value(p["WFInput"]))

    def removeevents(self, p):
        gone = self.value(p["WFInputEvents"])
        assert gone and not p["WFCalendarIncludeFutureEvents"]
        self.confirmed.append(len(gone))
        self.calendar[:] = [e for e in self.calendar if not any(e is g for g in gone)]

    def addnewevent(self, p):
        assert not p["ShowWhenRun"] and not p["WFCalendarItemAllDay"] and p["WFAlertTime"] == "None"
        self.calendar.append({k: self.value(p[f"WFCalendarItem{key}"]) for k, key in
                              [("title", "Title"), ("start", "StartDate"), ("end", "EndDate"), ("notes", "Notes")]})

    def notification(self, p):
        pass


def titles(calendar):
    return [(e["title"], e["start"], e["end"]) for e in calendar]


def test_it_adds_what_the_app_sends():
    app = Shortcuts([])
    app.run(TEXT)
    assert titles(app.calendar) == [("judo", "2026-12-14 16:45", "2026-12-14 18:15"), ("call, then tea & cake", "2026-12-15 19:00", "2026-12-15 20:00")]
    assert not app.confirmed  # nothing to remove, so it doesn't ask


@pytest.mark.parametrize("find", ["as asked", "everything"])  # everything: even if the app ignored what the Shortcut looks for
def test_sent_again_it_replaces_its_own_events_and_never_touches_yours(find):
    app = Shortcuts([dict(MINE)], find)
    app.run(TEXT)
    app.run(TEXT.replace("16:45", "17:30"))
    assert app.calendar[0] == MINE
    assert titles(app.calendar[1:]) == [("judo", "2026-12-14 17:30", "2026-12-14 18:15"), ("call, then tea & cake", "2026-12-15 19:00", "2026-12-15 20:00")]
    assert app.confirmed == [2]  # it asks once, not for each


def test_what_was_sent_for_earlier_days_stays():
    app = Shortcuts([])
    app.run(TEXT)
    app.run("2026-12-15 00:00@2027-12-15 00:00")  # the next day, with nothing planned
    assert titles(app.calendar) == [("judo", "2026-12-14 16:45", "2026-12-14 18:15")]


def test_when_you_add_it_it_asks_which_calendar():
    [question] = plistlib.loads(shortcut.plist())["WFWorkflowImportQuestions"]
    action = plistlib.loads(shortcut.plist())["WFWorkflowActions"][question["ActionIndex"]]
    assert action["WFWorkflowActionIdentifier"].endswith("addnewevent") and question["ParameterKey"] == "WFCalendarDescriptor"
