# Open decisions for you

These are the choices I could not settle from the research. Each changes what gets built next.

1. **Where does data live: in the core or in the host?** watch-me keeps values in the host and has the chart send `model.increment`. The model above keeps data in the core. Core-side data puts all behaviour in one replayable trace. Host-side data keeps the chart language simple (SCXML's datamodel is weak). I recommend core-side.
2. **One view function, or a view fragment per state?** Per-state fragments make the screen structure follow the statechart nesting, which suits HMIs. A single function is simpler for canvas apps. Both can coexist.
3. **Notation.** Plain SCXML plus a data schema and a port list, or a small notation of your own like the Mastermind sheet. SCXML has tools and Qt support; it is verbose and its datamodel is ECMAScript.
4. **How strict is "no shared data"?** Strict message passing between components is clean but makes, for example, a selection that several panels read slightly awkward. Read-only props passed down is the proposed compromise.

# Suggested next steps

1. Fix the notation for one component. Write Mastermind and the HMI workout flow in it.
2. A Python reference interpreter for the step rule (about 300 lines): statechart selection, actions, timers scoped to states, a fake adapter per port, trace output.
3. Trace conformance, as in watch-me's `verify.py`: the same event script must give the same trace in Python and in C++/Qt.
4. Then a C++/Qt host: the chart through Qt SCXML or a small generated `switch`, data as a plain struct, the view in QML bound to it.
5. In parallel, the 30-program coverage sample.
