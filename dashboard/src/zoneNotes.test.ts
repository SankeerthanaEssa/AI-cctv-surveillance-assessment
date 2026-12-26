import { describe, expect, it } from 'vitest'
import { zoneNotes } from './zoneNotes'

const check = { zone: 'Bay', entered: 0, passed_in_front: 0, looks_misplaced: false }

describe('notes about zones', () => {
  it('warns when people passed but no feet entered', () => {
    const [note, ...rest] = zoneNotes([{ ...check, passed_in_front: 6, looks_misplaced: true }])
    expect(rest).toEqual([])
    expect(note!.warning).toBe(true)
    expect(note!.text).toContain('6 tracks passed in front of "Bay", but no feet entered it')
    expect(note!.text).toContain('floor')
  })

  it('only informs when others did enter', () => {
    const [note] = zoneNotes([{ ...check, entered: 2, passed_in_front: 1 }])
    expect(note).toEqual({ warning: false, text: '"Bay": 2 tracks entered, and 1 track only passed in front of it.' })
  })

  it('says nothing when nobody passed, or when it is not known', () => {
    expect(zoneNotes([{ ...check, entered: 3 }])).toEqual([])
    expect(zoneNotes([check])).toEqual([])
    expect(zoneNotes(null)).toEqual([])
  })
})
