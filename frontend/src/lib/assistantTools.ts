/**
 * What the assistant does with each of its tools (spec 026, FR-12): a closed list, never the name
 * of a tool. A `Map`, because a model may ask for a tool named `constructor`.
 */
const PHRASES: ReadonlyMap<string, string> = new Map([
  ['get_current_time', "Consultation de l'heure"],
  ['write_todos', 'Organisation du travail'],
  ['ls', 'Lecture de ses notes de travail'],
  ['glob', 'Lecture de ses notes de travail'],
  ['grep', 'Lecture de ses notes de travail'],
  ['read_file', 'Lecture de ses notes de travail'],
  ['write_file', 'Écriture de ses notes de travail'],
  ['edit_file', 'Écriture de ses notes de travail'],
  ['delete', 'Écriture de ses notes de travail'],
  ['task', 'Travail confié à un assistant secondaire'],
])

export function assistantToolLabel(name: string): string {
  return PHRASES.get(name) ?? "Utilisation d'un outil"
}
