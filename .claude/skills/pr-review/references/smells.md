# Code smell baseline

Twelve smells from Martin Fowler, *Refactoring* (chapter 3), as listed by Matt Pocock's
`code-review` skill. Each one is a heuristic: report it as "possible <smell>", never as a
violation. A documented rule of this repository always wins over this list.

- **Mysterious Name**: a name that does not say what it does or holds. → Rename; if no honest
  name comes, the design is unclear.
- **Duplicated Code**: the same logic in more than one hunk or file. → Extract it once.
- **Feature Envy**: a function that uses another object's data more than its own. → Move it
  next to that data.
- **Data Clumps**: the same few values always passed together. → Make them one type.
- **Primitive Obsession**: a string or number standing for a domain concept (a time interval,
  a step, a status). → Give the concept its own small type.
- **Repeated Switches**: the same `if` or `match` on the same value in several places. → One
  mapping, shared.
- **Shotgun Surgery**: one change forces edits scattered across many files. → Gather what
  changes together.
- **Divergent Change**: one module edited for several unrelated reasons. → Split it.
- **Speculative Generality**: abstraction, parameters or hooks for needs nobody has. → Delete
  it until a real need appears.
- **Message Chains**: long `a.b().c().d()` navigation. → Hide the walk behind one function.
- **Middle Man**: a class or function that only passes calls on. → Call the target directly.
- **Refused Bequest**: a subclass that ignores most of what it inherits. → Use composition.
