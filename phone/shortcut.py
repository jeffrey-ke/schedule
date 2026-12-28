"""Makes the Shortcut that puts the schedule in the iPhone's Calendar: uv run python phone/shortcut.py, on a Mac signed in to iCloud.
Apple signs it, as iPhones refuse any other. Run it again after changing anything here, and commit the file it writes.

It's given text (calendar.js makes it): a line "from@to", then a line "start@end@name" for each event. A name can't have an @.
It removes what it added before between from and to, then adds the events. Everything it adds has MARK in its notes, and it looks for MARK
in each event again just before removing any: the app can replace a search it doesn't like with one for all of the next 7 days.
"""
import pathlib
import plistlib
import subprocess
import tempfile
import uuid

FILE = pathlib.Path(__file__).parent / "Send-Schedule.shortcut"  # the file's name becomes the Shortcut's, and calendar.js runs it by that
MARK = "From the Schedule app. Sending again replaces this."


def ref(value, **more):
    return {"WFSerializationType": "WFTextTokenAttachment", "Value": {**value, **more}}


def text(attachment):
    return {"WFSerializationType": "WFTextTokenString", "Value": {"string": "\ufffc", "attachmentsByRange": {"{0, 1}": attachment["Value"]}}}


INPUT = ref({"Type": "ExtensionInput"})
ITEM, INDEX, OLD = [ref({"Type": "Variable", "VariableName": name}) for name in ["Repeat Item", "Repeat Index", "Old"]]
ITEMS_NOTES = ref(ITEM["Value"], Aggrandizements=[
    {"Type": "WFCoercionVariableAggrandizement", "CoercionItemClass": "WFCalendarEventContentItem"},
    {"Type": "WFPropertyVariableAggrandizement", "PropertyName": "Notes"}])


class Steps(list):
    def id(self):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"schedule {len(self)}")).upper()  # the same each time it's made

    def add(self, name, output="", **parameters):
        """Adds a step, and returns a reference to what comes out of it."""
        step = self.id()
        self.append({"WFWorkflowActionIdentifier": f"is.workflow.actions.{name}", "WFWorkflowActionParameters": {"UUID": step, **parameters}})
        return ref({"Type": "ActionOutput", "OutputUUID": step, "OutputName": output})

    def around(self, name, inside, **parameters):
        """A repeat or an if, with what inside() adds in it."""
        group = self.id()
        self.add(name, GroupingIdentifier=group, WFControlFlowMode=0, **parameters)
        inside()
        self.add(name, GroupingIdentifier=group, WFControlFlowMode=2)

    def when(self, subject, condition, inside, **value):
        self.around("conditional", inside, WFInput={"Type": "Variable", "Variable": subject}, WFCondition=condition, **value)

    def split(self, what, **at):
        return self.add("text.split", "Split Text", text=text(what), **at)

    def item(self, n, of):
        return self.add("getitemfromlist", "Item from List", WFInput=of, WFItemSpecifier="Item At Index", WFItemIndex=str(n))


def steps():
    s, CONTAINS, HAS_ANY, IS_GREATER, IS_BETWEEN = Steps(), 99, 100, 2, 1003
    lines = s.split(INPUT, WFTextSeparator="New Lines")

    days = s.split(s.item(1, lines), WFTextSeparator="Custom", WFTextCustomSeparator="@")
    first, last = [s.add("detect.date", "Dates", WFInput=s.item(n, days)) for n in (1, 2)]
    found = s.add("filter.calendarevents", "Calendar Events", WFContentItemFilter={
        "WFSerializationType": "WFContentPredicateTableTemplate",
        "Value": {"WFActionParameterFilterPrefix": 1, "WFContentPredicateBoundedDate": True, "WFActionParameterFilterTemplates": [
            {"Property": "Start Date", "Operator": IS_BETWEEN, "Bounded": True, "Removable": False, "Values": {"Date": first, "AnotherDate": last}},
            {"Property": "Notes", "Operator": CONTAINS, "Removable": True, "Values": {"String": MARK}}]}})
    s.around("repeat.each", lambda: s.when(ITEMS_NOTES, CONTAINS, lambda: s.add("appendvariable", WFVariableName="Old", WFInput=ITEM),
                                           WFConditionalActionString=MARK), WFInput=found)
    s.when(OLD, HAS_ANY, lambda: s.add("removeevents", WFInputEvents=OLD, WFCalendarIncludeFutureEvents=False))

    def add():
        parts = s.split(ITEM, WFTextSeparator="Custom", WFTextCustomSeparator="@")
        start, end, name = [s.item(n, parts) for n in (1, 2, 3)]
        s.add("addnewevent", "New Event", WFCalendarItemTitle=text(name), WFCalendarItemStartDate=text(start), WFCalendarItemEndDate=text(end),
              WFCalendarItemNotes=MARK, WFCalendarItemAllDay=False, WFAlertTime="None", ShowWhenRun=False)
    s.around("repeat.each", lambda: s.when(INDEX, IS_GREATER, add, WFNumberValue="1"), WFInput=lines)
    s.add("notification", WFNotificationActionBody="Your schedule is in Calendar.", WFNotificationActionSound=False)
    return s


def plist():
    actions = list(steps())
    adds = next(i for i, a in enumerate(actions) if a["WFWorkflowActionIdentifier"].endswith("addnewevent"))
    return plistlib.dumps({
        "WFWorkflowActions": actions,
        "WFWorkflowImportQuestions": [{"ActionIndex": adds, "Category": "Parameter", "ParameterKey": "WFCalendarDescriptor",
                                       "Text": "Which calendar should your schedule go in?"}],
        "WFWorkflowClientVersion": "4018.0.4", "WFWorkflowMinimumClientVersion": 900, "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 463140863, "WFWorkflowIconGlyphNumber": 61440},
        "WFWorkflowTypes": [], "WFQuickActionSurfaces": [], "WFWorkflowInputContentItemClasses": ["WFStringContentItem"],
        "WFWorkflowOutputContentItemClasses": [], "WFWorkflowHasShortcutInputVariables": True, "WFWorkflowHasOutputFallback": False,
    }, fmt=plistlib.FMT_BINARY)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        unsigned = pathlib.Path(folder) / FILE.name
        unsigned.write_bytes(plist())
        # anyone: the other way of signing puts the owner's own contact details in the file
        subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(unsigned), "--output", str(FILE)], check=True)
