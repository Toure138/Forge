interface Props {
  header: readonly string[]
  rows: readonly string[][]
  className: string
}

/** The rows of a sheet, in a passage of a document: untrusted, React text only. */
export function SheetRows({ header, rows, className }: Props) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="Lignes du passage"
      className={`overflow-x-auto text-sm leading-snug ${className}`}
    >
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="border-b border-current">
            {header.map((cell, n) => (
              <th key={n} scope="col" className="px-2 py-2 font-semibold">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, n) => (
            <tr key={n} className="border-b border-current/20">
              {row.map((cell, m) => (
                <td key={m} className="px-2 py-2 align-top">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
