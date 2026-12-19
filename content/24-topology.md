# Topology: which nestings the graph supports

Chapter *A structure theorem* shows that timing forces some structure: a timer needs an owner that contains every state the program visits while the timer runs. Everything else about a hierarchy is a choice. Without timers, any nested chart can be flattened without changing what it does.

This chapter is about that choice. Given a state graph, which groupings does the graph support, and what does each one cost? Chapter *From a flat statechart to a nested one* gives the moves (group, lift, factor) and the reasons a group can have (C1–C4). This chapter adds criteria for choosing between groupings, and a way to compare two hierarchies.

The structure has two independent halves:

- **Entry structure: where you come from.** The dominator tree bounds where a group's door can be. Its maximal regions are canonical.
- **Exit structure: which branches a group can carry for all its members.** The sets of states that share a branch decide this, with shadowing and branch order as complications. Branches that cross force a choice, and the chapter measures its cost.

A group is ideal when both halves agree. Where they disagree, two hierarchies differ by a vector of costs, and the useful answer is the set of hierarchies that no other beats on every cost.

## What a group buys

A compound state over a set of leaves can do the following. Each item extends the reasons C1–C4 of chapter 22.

| Reason | What the group does |
|---|---|
| **C1** Events | Writes a shared branch once (lifting) |
| **C2** View | Gives a view fragment its members share |
| **C3** Timers and ports | Owns a timer whose lifetime spans its members (chapter *A structure theorem*), or shared entry and exit actions |
| **C4** Guards | Replaces an `any` of `in:` conditions with one `{in: Group}` |
| **C5** Entry (new) | Gives one door in: callers target the group, and its `initial` decides where they land |

Parallel regions are a sixth option, when the graph factors as a product (chapter 22).

A group can't remove a cycle. It only decides which group each cycle lives in.

## Setting

- **The flat graph.** Start from the flat form of a component: its leaves, with each leaf's ordered branch list per event. A branch is (event, guard, actions, target).
- **The edges.** G has an edge s → t when a branch of s targets t. Eventless and timer branches count.
- **The rest state and the start-up states.**
  - A component that settles back to one state between tasks has a **rest state** r.
  - Entry structure is computed on G restricted to the states reachable from r.
  - States before r are **start-up states**. An edge from a start-up state into the middle of a region (a restored session, a deep link) is reported as a **start-up leak**.
- **Branch selection.** This is the rule in chapter 22 and in `select` in `rcm/runtime.py`. For each active leaf, the branches for an event are tried from the leaf upwards. The first enabled branch wins. So a branch on a group applies to a member only if no lower branch for that event is enabled. A lower unguarded branch **shadows** it.

## Step 0: universal branches

Some branches are carried by nearly every state, such as "error from anywhere" or "sign out from anywhere". Written flat, they are many edges into a few hub states. Those edges dominate in-degree statistics, add the same exits to every region, and make cycle-breaking by hub removal look hopeless.

There are two uses of such a branch, and they have different rules:

- **For the exit half,** lift it to the root and analyse the remaining branches. Lifting changes the text, not the graph.
- **For the entry half,** compute dominators on the **full** graph. Leave a universal branch out of the entry analysis only if every path out of its target reaches r before any other state (for example, a sign-out that always goes back to rest). Edges into such a hub change only the hub's own place in the tree, because every path through r starts again from r. A sign-out screen that can "cancel" back to where the user was, or "switch user" into a flow, doesn't qualify. An error hub that returns "to where you were", through history or otherwise, is a real extra entry into every region, and has to be counted.

Before treating many edges into a hub as one branch, check that the carrier set confirms it. Edges with different events or guards into the same state are different branches.

## Entry structure: the dominator tree

**Dominators.** A state d **dominates** a state m if every path from r to m passes through d. Every reachable state other than r has an *immediate* dominator, and these form the **dominator tree**. Cooper, Harvey and Kennedy's iterative algorithm computes it.

**Single-entry region.** A set R of states reachable from r, with a door d in R, is a single-entry region if every edge from outside R into R targets d.

**Theorem E1.**
1. d's dominator subtree is a single-entry region with door d.
2. Every single-entry region with door d that does not contain r (or has d = r) lies inside d's subtree.

So the subtree is the largest such region.

**Proof.**
1. Let x → m be an edge from a reachable x outside the subtree to a member m ≠ d. Because x is not dominated by d, some path from r to x avoids d. Extending it by the edge x → m gives a path from r to m that avoids d. That contradicts the assumption that d dominates m.
2. Let R be single-entry with door d, with r ∉ R, and let m be a member. Take any path from r to m. It starts outside R, so its last entry into R is through d. So d dominates m. ∎

The condition on r matters. The set of all reachable states has no entering edges, so it counts as single-entry for any door.

**Consequences.**
- **Disjoint or nested.** Dominator subtrees are always nested or disjoint.
- **Recursion is lossless.** Restrict the dominator tree to a subtree, rooted at its door. The result is the dominator tree of that subgraph.

  *Proof.* Let u be a member other than d. Then u doesn't dominate d, so some path from r to d avoids u. Join it to any path from d to m inside the subtree. Conversely, any path from r to m stays inside the subtree after its *last* visit to d (by 1).
  So recursing region by region gives the global tree. The sizes always add up, by construction.
- **Canonical, but not compulsory.** Only the maximal regions (the subtrees) are canonical. Smaller single-entry regions exist, and they can cross: on a path r → d₁ → d₂ → m, both {d₁, d₂} and {d₂, m} are single-entry. Which subtrees become groups is a choice:
  - A **chain** (a state with one child in the tree) should be collapsed. A linear wizard r → s₁ → … → sₙ → r has a path for its dominator tree, and n nested groups would be absurd.
  - Make a subtree a group when another reason applies as well: C1–C4, or a name readers need.

**Entry leaks.** For any group R, an **entry leak** is an edge from outside R into a member other than R's initial leaf.
- Statecharts allow entry leaks (cross-level transitions). They cost readability and encapsulation, not expressiveness.
- Dominator subtrees have none.
- Re-entry through history targets the group, not a member, so it is not a leak.

**Cycles.** A cycle is **irreducible** when no member dominates all the other members. Then any single-entry region that contains the cycle has its door outside the cycle. That door dominates all of the cycle's entries, so the region also contains the paths from the door to the cycle. A group around the cycle alone leaks.

**Robustness.** One new edge can reshape the dominator tree, for example a deep link, or a shortcut from rest into the middle of a flow. Groups built on dominator regions can become leaky as a program evolves. That is a maintenance cost worth stating whenever a door is chosen.

## Exit structure: carrier sets, shadowing and order

**Carrier set.** S(b) is the set of leaves whose list for b's event contains b (same guard, actions and target).

**Placing a branch once.** A tree can write b once, on a node N, when all four of these hold:

1. **Cover.** S(b) ⊆ leaves(N).
2. **Shadow.** Every other leaf under N shadows b's event. It has an unguarded branch for that event placed below N, its own or an intermediate group's. A guarded one doesn't count: when its guard is false, the event falls through to N.
3. **Order.** In every leaf of S(b), the branches for b's event that come before b are exactly the ones placed below N, in the same order. Branches that come after b are placed above N. Branches with disjoint guards may be reordered.
4. **Target.** b's target is outside N (L3), or the lifted transition exits and re-enters only states with no entry or exit actions, no timers and no history. That includes:
   - N;
   - every group between N and the target;
   - if N's parent is parallel, all of its regions, because the domain skips parallel states.

   A branch on N with a target inside N exits and re-enters N, which re-runs its entry and exit, restarts its timers and resets its history. (L4 of chapter 22 makes the same point for timers that move up.)

**Theorem X1.** Let O(b) be the leaves that don't carry b but always shadow b's event: their branches for it are exhaustive, so some branch is enabled for every reachable data value. An unguarded branch is the simple, syntactic case. With O(b) taken syntactically, the "only if" below holds relative to that notion. Then every branch can be written once if and only if there is a laminar family of leaf sets containing, for each b, a set N_b with S(b) ⊆ N_b ⊆ S(b) ∪ O(b), and conditions 3 and 4 hold for those sets. In particular:
- **Laminar carrier sets are enough** (N_b = S(b)), provided order and target allow it.
- **Crossing carrier sets are not necessarily fatal.** When the extra leaves shadow the event with branches they already have, one placement can cover both.

*Proof.*
- **The placements must have that shape.** If b is written once, on N, then leaves(N) contains S(b) (cover), and every other leaf under N shadows the event, so it lies in O(b). The leaf sets of a tree's nodes are laminar.
- **Such a family gives a tree.** A laminar family, together with the singletons, is the set of leaf sets of a tree. Put b on N_b. Conditions 3 and 4 make the selection rule reproduce each leaf's list. ∎

Two examples, both run in the interpreter:
- **Crossing sets written once.** L1 has `e→X`. L2 has `e→X` and `f→Z`. L3 has `e→Y` and `f→Z`. The carrier sets {L1, L2} and {L2, L3} cross. Yet Top{L1, G{L2, L3}} writes every branch once, because L3's own `e→Y` shadows the `e→X` on Top.
- **Laminar sets in the wrong order.** L1 and L2 have `e: [{if: g, to: X}, {to: Y}]`, and L3 has `e: {if: g, to: X}`. The carrier sets are laminar. But `e→Y` must go on {L1, L2}, below the guarded `e→X` on the parent, which inverts the order. The traces differ.

Whether such a laminar family exists, in general and efficiently, is a sandwich problem. Its complexity is open here.

X1 covers event branches and eventless branches. Timer branches (`after`) move only under L4 and chapter *A structure theorem*, because moving one changes the timer's lifetime.

**Branch cost.** The branch cost of a tree is the total number of placements of all branches. A no-op branch added only to shadow (`{}`) is also a placement, and it changes `fired` in the trace.

**When sets cross with no shadowing,** the choices are:
- **One becomes the group.** The other branch is written more than once.
- **Parallel regions,** when the crossing follows a product pattern (chapter 22).
- **Shadowing,** at the price of explicit overrides.
- **Change the behaviour slightly,** so that the sets nest.

**Single exit.** A region whose leaving branches all go to one target has a **single functional exit**, and reads like a corridor. That is about targets. Branch cost is about whether branches are identical.

## Putting the halves together

**Three kinds of group.** A hierarchy has to reconcile:
- **Forced groups:** timer owners (chapter *A structure theorem*). They can only be removed by paying that chapter's costs: zombie timers, relays, deadline fields in the data, or leaves that count time.
- **Entry groups:** dominator subtrees (C5).
- **Exit groups:** carrier placements (C1). C2, C3 and C4 give further reasons for a group.

**When they conflict:**
- **A forced group that crosses a dominator region** keeps its entry leaks, unless its owner is enlarged to the enclosing single-entry region. Enlarging costs zombie firings (chapter *A structure theorem*), so leaks and zombies trade against each other.
- **An exit branch whose target lies inside a forced group** can't be lifted onto that group (condition 4).
- **An exit group that crosses a dominator region** is a choice: compare its saved copies with its leaks.

**The cost vector.** For each candidate hierarchy:

| Cost | Measures |
|---|---|
| Branch placements | Shared branches written more than once, and no-op overrides |
| Entry leaks | Edges into a group that bypass its initial leaf. Start-up leaks are reported separately |
| Timer costs | Zombies, relays, deadline fields, time-counting leaves (chapter *A structure theorem*) |
| C2 / C4 | View fragments shared or split; `in:` guards that become simple or stay lists |
| Depth and number of groups | The reader's navigation cost |
| Robustness | How many groups a plausible new edge (a deep link) would make leaky |

**Comparing hierarchies.** The costs are a vector, not a score. The useful output is the **Pareto set**: the candidate hierarchies that no other candidate beats on every cost. Each one is a defensible design. Moving between them trades one named cost for another.

**Order of work.**
1. Handle the universal branches (step 0).
2. Place the forced timer groups (chapter *A structure theorem*).
3. Compute the dominator tree, collapse chains, and keep the regions that have a reason.
4. Place the branches (X1), noting where carrier sets cross and whether shadowing resolves it.
5. Look for product patterns.
6. Report the cost vector of each candidate, and the Pareto set.

## A worked example

**The behaviour.**
- **States.** A rest state R; a two-page form A1 ⇄ A2 (`next`, `back`); and a confirmation B.
- **From rest.** R has `a → A1` and `b → B`.
- **Through the flow.** A2 has `done → B`, and B has `ok → R`.
- **Cancel.** A1, A2 and B all have `cancel → R`.

**Dominators.** A1 dominates A2. B is reachable from R directly, so its immediate dominator is R. The regions are {A1, A2} (door A1) and {B}.

**Carrier set.** S(cancel) = {A1, A2, B}.

| Hierarchy | Shape | Cancel written | Entry leaks | Depth |
|---|---|---|---|---|
| H1 | Work{Form{A1, A2}, B}, with cancel on Work | 1 | 1 (R → B bypasses Work's initial) | 2 |
| H2 | Form{A1, A2} and B, with cancel on Form and on B | 2 | 0 | 1 |
| H3 | Flat | 3 | 0 | 0 |

Among these three candidates, each is Pareto-optimal:
- **H1** follows the exit structure and pays a leak.
- **H2** follows the entry structure and pays a copy.
- **H3** pays copies for no depth.

The Pareto set depends on which candidates are considered. H4 = Work{A1, A2, B}, with cancel on Work, has 1 placement, 1 leak and depth 1, so it beats H1 on every cost.

Now give the form a 60-second timeout that runs across A1 ⇄ A2, a deadline the data doesn't record (assume `next` and `back` leave the data unchanged, so the timeout is a span). Chapter *A structure theorem* then forces Form as the timer's owner:
- **H1 becomes defensible again.** H4 has no Form group, so its owner for the timeout would be Work. Work covers B, so the timer runs on in B as a zombie, which is a timer cost that H1 doesn't pay.
- **H3 stays Pareto-optimal only by paying a timer cost:** a deadline field, or leaves that count time.

## Case study: a production state graph

These numbers come from an analysis of a production app's flat statechart, which had 135 top-level states and 527 transitions. The app is not named here. Its users' intuition was that it is "mostly linear": start-up, rest, one task, sign out, rest again, with a few contained cycles.

**What failed.**
- **One big component.** 130 of the 135 states lie in one strongly connected component, so each can reach every other.
- **Hub removal.** Removing all edges into the busiest hub (sign-out, in-degree 74) shrank the component only to 122. Removing hubs one at a time needed 70 states before the graph became acyclic.
- **Cycle-breaking.** A heuristic minimum set of edges to cut cycles held 108 edges (about 20%).
- **Many local cycles.** There were 56 two-way pairs: multi-page settings screens with back links, routers and their submenus, and a "repeat the task" loop that never passes through rest.

That is consistent with step 0:
- The hub's edges look like one universal branch written many times. The carrier set would confirm whether it is.
- The cycles are local, so removing hubs can't break them.

**What worked: the dominator tree from the rest state.**
- **Regions.** The rest state's children are 11 regions, of 63, 27, 15 and 12 states, plus seven small ones. Their sizes add up to the 131 reachable states other than rest, by construction.
- **Recursion.** Recursing into the large regions gives nested sub-regions. One of them, inside the 27-state region, contains the repeat loop.
- **Local cycles stay local.** The settings carousels sit inside single regions.
- **Leaving out sign-out was safe, if it returns only to rest.** Step 0's rule then allows excluding it from the entry analysis. Whether the errors, which are reachable from anywhere, return to rest decides whether they may be left out too.

**What the exits showed.**
- **Functional exits.** With sign-out and the errors excluded, 6 of the 11 regions have a single functional exit. 5 have several, including the two largest.
- **The core.** Collapse each region to its door. Then 8 regions (96% of the states) are mutually reachable, and 3 are one-way: sign-out and two side trips back to rest. Mutual reachability says users can get from any of the 8 to any other, not that every order is direct. The domain reading, free navigation within a session, is plausible but it is an interpretation.

**What the theory adds.**
- **The 11 regions are the largest single-entry groups below rest.** Any single-entry group that doesn't contain rest lies inside one of them (Theorem E1). The regions themselves are single-entry within the part of the graph reachable from rest. Start-up leaks into them were not checked.
- **Multiple exits are not a defect** of the regions. They are the exit half.
- **Next: placements inside each region.** Compute the carrier sets, shadowing included, inside each region. That shows whether the regions are also exit groups (ideal), or where the two halves disagree and what each option costs.
- **The core can be named, but not dissolved.** One group over the 8 regions would be entered from rest through several doors, so its price is entry leaks: one per edge from rest into a door that isn't the group's initial leaf.

## The tool

```
python3 -m rcm topology SPEC.yaml [--rest STATE] [--universal FRACTION] [--depth N]
                                  [--candidate "G=A,B;H=C,D" ...] [--json]
```

The input is a flat statechart, as for `rcm nest`. The rest state defaults to the root's initial state. The report has six parts:

1. **The graph:** states, edges, the rest state, and the start-up and unreachable states.
2. **Universal branches (step 0):** branches carried by at least `--universal` of the reachable leaves (0.75 by default), and root-level branches with a target. Each is either left out of the entry analysis (every path out of its target goes to rest first) or kept.
3. **Entry structure:** the dominator regions below the rest state, with chains collapsed (`A > B > C`). For each region it gives its size, its functional exits (universal branches excluded) and its start-up leaks, nested to `--depth` levels.
4. **Cycles:** the strongly connected components without the rest state. Each one is marked with its header, or as irreducible. The report also lists the regions that reach each other.
5. **Exit structure:** pairs of carrier sets that cross, and whether shadowing resolves the crossing: one of the two widens to their union, and the other leaves shadow it (X1, with O(b) syntactic).
6. **Candidates:** the flat chart, the groups `rcm nest` chooses, the dominator regions, and any given with `--candidate`.
   - **Building them.** Each candidate is built with `rcm nest`'s lifting, so its behaviour is unchanged.
   - **Costs.** Each gets a cost vector: placements, entry leaks, start-up leaks, depth and groups. Entry leaks are counted for each group's best initial leaf.
   - **The Pareto set** is marked with `*`.
   - **Group lines.** Each candidate's groups are printed as `--group` lines, ready to pass to `rcm nest --verify`.

**Limits.**
- **Placements are an upper bound.** `rcm nest` lifts only under L1–L4 and doesn't use shadowing.
- **Not computed:** timer costs (use `rcm classify`), shared views (C2), and robustness to new edges.

**The examples.**
- **The worked example above** is `tests/fixtures/topology/form.yaml`. The tool reproduces its numbers.
- **The flat watch** (`tests/fixtures/flatwatch.yaml`) shows a real trade-off:
  - `rcm nest`'s groups: 35 placements and 1 entry leak;
  - the dominator regions: 37 placements and no leaks.

  Both are in the Pareto set.

## Open questions

- **The sandwich problem in X1.** How hard is it to find a laminar family between S(b) and S(b) ∪ O(b) that also respects order?
- **Several rest states, or none.** Should there be one dominator tree per rest state, or a virtual root?
- **Product patterns.** How close to a product must a graph be for parallel regions to pay?
- **Corridors.** The program structure tree of Johnson, Pearson and Pingali describes single-entry, single-exit regions using dominators and post-dominators together. Does it give the right notion of a "corridor" in a cyclic GUI graph?

## References

From memory; to be checked.
- Lengauer and Tarjan, "A fast algorithm for finding dominators in a flowgraph", *TOPLAS* 1(1), 1979.
- Cooper, Harvey and Kennedy, "A simple, fast dominance algorithm", *Software Practice and Experience*, 2001.
- Hecht and Ullman, "Characterizations of reducible flow graphs", *JACM* 21(3), 1974.
- Johnson, Pearson and Pingali, "The program structure tree", *PLDI*, 1994.
- Tarjan, "Depth-first search and linear graph algorithms", *SIAM J. Computing* 1(2), 1972.
- Eades, Lin and Smyth, "A fast and effective heuristic for the feedback arc set problem", *IPL* 47(6), 1993.
