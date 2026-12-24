const EXAMPLES = [
  'How much did Apple spend on R&D in fiscal 2025?',
  'What were the net sales of each Amazon segment in fiscal 2025?',
  'What did NVIDIA say about export controls in fiscal 2025?',
]

/** What can be asked. A click only fills the input, because each question uses up Groq's daily limit. */
export function Examples({ onChoose }: { onChoose: (question: string) => void }) {
  return (
    <div className="grid gap-3 text-sm">
      <p className="max-w-[60ch] text-muted-foreground">
        Answers come from the 10-K filings of Apple, Amazon, Alphabet, Microsoft and NVIDIA for
        fiscal 2021 to 2025.
      </p>
      <ul aria-label="Examples" className="-mx-2 grid justify-items-start gap-1">
        {EXAMPLES.map((question) => (
          <li key={question}>
            <button
              type="button"
              onClick={() => onChoose(question)}
              className="cursor-pointer rounded-md px-2 py-1.5 text-left underline decoration-input underline-offset-4 outline-ring transition-colors duration-150 hover:bg-muted focus-visible:outline-2"
            >
              {question}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
