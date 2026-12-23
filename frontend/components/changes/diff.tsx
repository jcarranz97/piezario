/** A unified diff, coloured by line. Plain text: nothing in it is markup. */
export function Diff({ text }: { text: string }) {
  const lines = text.replace(/\n$/, "").split("\n").slice(2);
  return (
    <pre className="max-h-[32rem] overflow-auto rounded-lg border border-separator py-2 text-xs leading-5">
      <code className="block w-max min-w-full">
        {lines.map((line, i) => (
          <span
            key={i}
            className={`block px-3 ${
              line.startsWith("+")
                ? "bg-success/15"
                : line.startsWith("-")
                  ? "bg-danger/15"
                  : line.startsWith("@@")
                    ? "text-muted"
                    : ""
            }`}
          >
            {line || " "}
          </span>
        ))}
      </code>
    </pre>
  );
}
