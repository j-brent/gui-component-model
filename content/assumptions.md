# Assumptions

- Scope is the **application level**. The toolkit (event loop, rendering, layout, input routing) is assumed and treated as given, as you asked.
- "GUI program" means any program a person uses through a screen: desktop, mobile, web or embedded.
- The nine test programs are modelled at *outline* depth: enough states and transitions to show the structure and the stress points, not a full specification. Only Mastermind is specified completely.
- Your watch-me and Blackjack repositories were read from their public GitHub versions. Mastermind is not in your repositories, so it was modelled from scratch.
- The HMI example is generic. It assumes nothing about your company's product beyond what you said: a Qt touchscreen on training equipment, with a controller library.
- The step rule follows SCXML's interpretation algorithm where the two could differ, because Qt implements it and your watch-me already relies on it.
- I did not try to estimate coverage as a percentage. The test bench shows *which kinds* of program fit, not *how many*.
