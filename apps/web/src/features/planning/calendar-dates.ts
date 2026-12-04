export type CalendarView = "day" | "week" | "month";
export type CalendarSelection = ReturnType<typeof calendarPeriod> & {
  anchor: string;
  today: string;
  view: CalendarView;
};

export function localDay() {
  const parts = new Intl.DateTimeFormat("en", { year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date());
  return ["year", "month", "day"].map((kind) => parts.find((part) => part.type === kind)?.value).join("-");
}

// Task dates are civil dates. UTC arithmetic here avoids shifting them at DST boundaries.
function dateValue(day: string) {
  return new Date(`${day}T00:00:00Z`);
}

function isoDay(date: Date) {
  return date.toISOString().split("T")[0];
}

function addDays(day: string, count: number) {
  const date = dateValue(day);
  date.setUTCDate(date.getUTCDate() + count);
  return isoDay(date);
}

function monday(day: string) {
  return addDays(day, -((dateValue(day).getUTCDay() + 6) % 7));
}

function firstOfMonth(day: string, offset = 0) {
  const date = dateValue(day);
  date.setUTCMonth(date.getUTCMonth() + offset, 1);
  return isoDay(date);
}

export function calendarPeriod(day: string, view: CalendarView) {
  const first = firstOfMonth(day);
  const start = view === "day" ? day : monday(view === "week" ? day : first);
  let end = addDays(start, view === "day" ? 1 : 7);
  if (view === "month") {
    const nextMonth = firstOfMonth(day, 1);
    const lastMonday = monday(addDays(nextMonth, -1));
    end = addDays(lastMonday, 7);
  }
  const days = [];
  for (let date = start; date < end; date = addDays(date, 1)) days.push(date);
  return { start, end, days };
}

export function moveCalendar(day: string, view: CalendarView, direction: -1 | 1) {
  return view === "month" ? firstOfMonth(day, direction) : addDays(day, direction * (view === "week" ? 7 : 1));
}

const longDate = new Intl.DateTimeFormat("ru", { dateStyle: "long", timeZone: "UTC" });
const monthYear = new Intl.DateTimeFormat("ru", { month: "long", year: "numeric", timeZone: "UTC" });
const calendarDay = new Intl.DateTimeFormat("ru", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

export function formatCalendarPeriod(day: string, view: CalendarView, days: string[]) {
  if (view === "month") return monthYear.format(dateValue(day));
  if (view === "day") return longDate.format(dateValue(day));
  return longDate.formatRange(dateValue(days[0]), dateValue(days[days.length - 1]));
}

export function formatCalendarDay(day: string) {
  return calendarDay.format(dateValue(day));
}
