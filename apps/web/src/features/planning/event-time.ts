export function localDateTime(value: string) {
  const date = new Date(value);
  const offset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}

export function eventInstant(value: string, original?: string) {
  // Keep the original instant in the repeated hour when an existing time is unchanged.
  if (original && localDateTime(original) === value) return original;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  const iso = date.toISOString();
  // Browsers shift nonexistent local times forward. Ask the user to select a valid time instead.
  return localDateTime(iso) === value ? iso : null;
}

export function localMidnight(day: string) {
  // Local calendar boundaries can be 23 or 25 hours apart.
  return new Date(`${day}T00:00:00`).toISOString();
}

const localTime = new Intl.DateTimeFormat("ru", { hour: "2-digit", minute: "2-digit" });

export function eventTimeLabel(startsAt: string, endsAt: string, dayStart: string, dayEnd: string) {
  const start = new Date(startsAt);
  const end = new Date(endsAt);
  const startsToday = start >= new Date(dayStart);
  const endsToday = end < new Date(dayEnd);
  if (startsToday && endsToday) return `${localTime.format(start)}–${localTime.format(end)}`;
  if (startsToday) return `с ${localTime.format(start)}`;
  if (endsToday) return `до ${localTime.format(end)}`;
  return "Весь день";
}
