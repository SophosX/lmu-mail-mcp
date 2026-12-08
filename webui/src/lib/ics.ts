/** Termin als .ics-Datei (Apple/Google/Outlook) - ganztaegig, mit Quelle. */
export function downloadIcs(date: string, title: string, description: string, url: string) {
  const d = date.replace(/-/g, "");
  const next = new Date(date + "T12:00:00");
  next.setDate(next.getDate() + 1);
  const d2 = next.toISOString().slice(0, 10).replace(/-/g, "");
  const esc = (s: string) => s.replace(/\\/g, "\\\\").replace(/[,;]/g, (m) => "\\" + m).replace(/\n/g, "\\n");
  const stamp = new Date().toISOString().replace(/[-:]/g, "").slice(0, 15) + "Z";
  const ics = [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//studi.//DE", "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
    `UID:${d}-${Math.random().toString(36).slice(2)}@studi.alexanderfesl.com`, `DTSTAMP:${stamp}`,
    `DTSTART;VALUE=DATE:${d}`, `DTEND;VALUE=DATE:${d2}`, `SUMMARY:${esc(title.slice(0, 120))}`,
    `DESCRIPTION:${esc(description.slice(0, 900) + "\nQuelle: " + url)}`, `URL:${url}`,
    "BEGIN:VALARM", "TRIGGER:-P2D", "ACTION:DISPLAY", `DESCRIPTION:${esc(title.slice(0, 80))}`, "END:VALARM",
    "END:VEVENT", "END:VCALENDAR",
  ].join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([ics], { type: "text/calendar;charset=utf-8" }));
  a.download = `termin-${date}.ics`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
