/** Unsaved Studio edits, shared with the shell so navigation can ask before discarding them. */
let dirty = false;

export function setStudioDirty(value: boolean): void {
  dirty = value;
}

export function confirmLeaveStudio(): boolean {
  if (!dirty) return true;
  if (!window.confirm("Discard unsaved workflow changes?")) return false;
  dirty = false;
  return true;
}
