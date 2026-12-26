import type { ZoneCheck } from './api'

const tracks = (count: number) => (count === 1 ? '1 track' : `${count} tracks`)

/** Explains zones that people passed in front of without their feet entering. */
export function zoneNotes(checks: ZoneCheck[] | null): { text: string; warning: boolean }[] {
  return (checks ?? [])
    .filter((check) => check.passed_in_front > 0)
    .map((check) =>
      check.looks_misplaced
        ? {
            warning: true,
            text:
              `${tracks(check.passed_in_front)} passed in front of "${check.zone}", but no feet entered it, so there are no alerts for it. ` +
              'It may be drawn on a wall. Upload the video again and draw the zone on the floor.',
          }
        : {
            warning: false,
            text: `"${check.zone}": ${tracks(check.entered)} entered, and ${tracks(check.passed_in_front)} only passed in front of it.`,
          },
    )
}
