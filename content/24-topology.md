# Topology: which nestings the graph supports

Chapter *A structure theorem* shows that timing forces some structure: a timer must have an owner that contains every state the program visits while the timer runs. Everything else about a hierarchy is a choice. Without timers, any nested chart can be flattened without changing what it does.

This chapter is about that choice. Given a state graph, which groupings does the graph itself support, and what does each one cost? Chapter *From a flat statechart to a nested one* gives the moves: group, lift and factor. This chapter gives criteria for choosing between them.

The answer has two independent halves:

- **Entry structure.** Where can a group be entered from outside? This half has a canonical answer: the dominator tree.
- **Exit structure.** Which branches can a group carry for all its members? This half has a canonical answer only when the sets of states that share each branch are nested. Otherwise there is a trade-off, and this chapter shows how to measure it.

A good group scores on both. Where the two disagree, comparing hierarchies is a matter of trade-offs, not a single ranking.

## What a group buys

A compound state over a set of leaves can do five things:

1. **Write a shared branch once.** Lifting, rules L1–L4 of chapter *From a flat statechart to a nested one*.
2. **Give one door in.** Callers target the group, and the group's `initial` decides where they land. The inside can then change without touching the callers.
3. **Own a timer** whose lifetime spans its members (chapter *A structure theorem*).
4. **Name a region** of the graph, for readers, and for the trace's `fired` and `after` fields.
5. **Host parallel regions,** when the graph factors as a product.

It can't remove a cycle. Cycles belong to the behaviour, and a hierarchy only decides which group each cycle lives in.

## Setting

- **The flat graph.** Start from the flat form of a component: its leaves, with each leaf's ordered list of branches. A branch is (event, guard, actions, target).
- **The graph G.** There is an edge s → t when some branch of s targets t. Eventless and timer branches count.
- **The rest state.** A component that settles back to one state between tasks (an idle screen, a main menu) has a **rest state** r. Everything reachable from r is the part of the program a user lives in. States before r (start-up) are handled separately.

## Step 0: lift the universal branches

Some branches are carried by nearly every state. "Error from anywhere" and "sign out from anywhere" are typical. In a nested chart they sit on the root, written once. In the flat graph they are hundreds of edges into a few hub states, and they hide every other structure:

- In-degree statistics are dominated by the hubs.
- Every region appears to have the same extra exits.
- Cycle-breaking by removing hub edges achieves little, because the hubs aren't where the cycles are.

So the first step is always to lift those branches to the root. Then analyse the rest. Formally:
- Let S(b) be the set of leaves that carry branch b in a position that allows lifting (L1 and L2).
- A branch with S(b) equal to every leaf belongs on the root.
- A branch with S(b) equal to almost every leaf belongs on the root with a few exceptions. The exceptions are either moved into a sibling group of the root, or override the branch locally with an earlier branch.

## Entry structure: the dominator tree

**Dominators.** Let G have the rest state r. A state d **dominates** a state m if every path from r to m passes through d. Every reachable state other than r has an *immediate* dominator, its nearest one, and these form a tree rooted at r: the **dominator tree**. Cooper, Harvey and Kennedy's iterative algorithm computes it.

**Single-entry region.** A set R of reachable states, with a door d in R, is a single-entry region when every edge from outside R into R targets d.

**Theorem E1. d's dominator subtree is a single-entry region with door d, and every single-entry region with door d lies inside it. So the subtree is the largest such region.**

**Proof.**
1. *The subtree is a single-entry region.* Let x → m be an edge from outside the subtree to a member m ≠ d. Since x is not dominated by d, some path from r to x avoids d. Extending it by x → m gives a path from r to m that avoids d. That contradicts the fact that d dominates m.
2. *Every single-entry region lies inside the subtree.* Let R be a single-entry region with door d, and take any path from r to a member m. The path enters R for the last time through d, because d is R's only door. So every path from r to m passes through d, and d dominates m. ∎

**Consequences.**
- **Dominator subtrees never overlap.** Two subtrees are nested or disjoint. So the dominator tree is a canonical nesting for "one door in". Given the rest state, there is no choice to make.
- **Recursion is lossless.** The dominator tree of a subtree, rooted at its door and restricted to its members, is the restriction of the global tree. Every path from r to a member enters through the door and then stays inside. So recursing region by region gives the same nested partition as the global tree, and the sizes always add up.
- **The door is the group's initial state.** Callers target the group, which is allowed by rule L3 of chapter 22.

**Entry leaks.** For any other choice of group R with an initial state i, the edges from outside R into members other than i are **entry leaks**. A statechart allows them (cross-level transitions), so they are a cost to reading, not to expressiveness. Dominator subtrees have no entry leaks.

**Cycles.** A cycle inside a single-entry region is fine. A cycle with two or more entries (an *irreducible* loop) can't be placed inside any single-entry region smaller than the one whose door dominates all of its entries. Any smaller group around it leaks.

## Exit structure: carrier sets

**Carrier set.** For each branch b, S(b) is the set of leaves that carry b identically and in a position that allows lifting (L1–L2).

**Theorem X1. A tree hierarchy can write every branch exactly once if and only if the carrier sets form a laminar family: any two of them are nested or disjoint.**

**Proof.**
- *Only if.* Writing b once means putting it on a node N whose leaves are exactly S(b). A lifted branch applies to every leaf below its node, so N's leaves can't be fewer or more than S(b). The one exception is a leaf that overrides b with an earlier branch, which is the "all but one" case below. The leaf sets of a tree's nodes are laminar, so the carrier sets must be.
- *If.* Conversely, a laminar family of sets, together with the singletons, is the set of leaf sets of a tree. ∎

**The cost of a tree.** When carrier sets cross, no tree writes every branch once. For a tree T, the number of copies of b is the number of maximal nodes of T whose leaves lie inside S(b). Leaves count as nodes. The **branch cost** of T is the total number of copies over all branches.

The flat chart has branch cost Σ|S(b)|. A tree reduces that cost by grouping, and crossing carrier sets are exactly what stops it reaching the minimum.

**Choosing between crossing carrier sets.** Suppose S(b₁) and S(b₂) cross. A tree can make at most one of them a node, and the other branch is then written more than once. The choices are:
- **Make one of them the group.** Pick the one that saves more copies, or the one whose group is also a single-entry region.
- **Use parallel regions.** When the crossing follows a product pattern (S(b₁) is one row of a grid and S(b₂) one column), two regions write each branch once. Chapter 22 calls this factoring as a product.
- **Change the behaviour slightly,** so that the sets nest. For example, a branch carried by "all but one" state can be lifted, with an override in the exception.

**Single exit.** A region whose branches leaving it all go to one target has a **single functional exit**. It reads like a corridor: one door in, one way out. That is about targets. Branch cost is about whether the branches are identical and so can be lifted. A region can have one exit target reached by different events, and many targets reached by one shared branch.

## Putting both halves together

A group is **ideal** when it is a single-entry region (it has no entry leaks) and the branches leaving it are shared by all its members (they lift). The two canonical structures need not agree:
- The dominator tree is about where you come from.
- The carrier sets are about where you can go.

A hierarchy that follows one usually pays in the other.

**Comparing two hierarchies A and B of the same graph.** Compute for each:

| Cost | Measures | Comes from |
|---|---|---|
| Branch copies | How many times shared branches are written | Carrier sets that cross the hierarchy |
| Entry leaks | Edges into a group that bypass its door | Groups that are not single-entry |
| Timer costs | Zombies, relays, deadline fields, leaves that count time | Chapter *A structure theorem* |
| Depth and number of groups | The reader's navigation cost | — |

These costs are a vector, not a score. If A improves on one cost at the price of another, the table says what the choice is. It doesn't make the choice.

**Order of work.**
1. Lift the universal branches (step 0).
2. Place the timers that structure is forced to hold (chapter 23). Those groups aren't optional.
3. Compute the dominator tree from the rest state. It is the default for entry.
4. Compute the carrier sets. Where they nest inside dominator regions, the group is ideal. Where they cross, decide using the cost table.
5. Look for product patterns, and use parallel regions where they appear.

## Case study: a production state graph

These numbers come from an analysis of a production app's flat statechart, with 135 top-level states and 527 transitions. The app is not named here. The users' intuition was that the app is "mostly linear": start-up, rest, one task, sign out, rest again, with a few contained cycles.

**What failed.**
- **The graph is one big cycle.** 130 of the 135 states lie in a single strongly connected component. Each can reach every other, including the rest state and the sign-out state.
- **Removing hubs didn't help.** Removing all edges into the busiest hub (the sign-out state, with in-degree 74) shrank the component only to 122. Removing hubs one at a time needed 70 of the 135 states before the graph became acyclic.
- **The cycles are many and local.** A heuristic minimum set of edges whose removal leaves no cycle needed 108 edges (about 20%). There were 56 two-way pairs:
  - multi-page settings screens with "back" links;
  - routers and their submenus;
  - a "repeat the task" loop that never passes through the rest state.

These failures are what step 0 predicts:
- The hub's 74 edges are one universal branch written 74 times.
- The cycles aren't concentrated in hubs, so removing hubs can't break them.

**What worked: the dominator tree from the rest state.**
- **Eleven regions.** The rest state's children in the dominator tree are 11 regions, with sizes adding up to exactly the 131 reachable non-rest states, as the dominator tree's partition guarantees. Four are substantial (63, 27, 15 and 12 states) and seven are small.
- **Recursion.** Recursing into the large regions gave sub-regions whose sizes also add up exactly. One is a 29-state sub-flow inside the 63-state region. Another holds the task-execution states, where the repeat loop lives, inside the 27-state region.
- **Local cycles stay inside one region.** The settings carousels, for example, sit within a single region instead of spanning the whole graph.

**What the exits showed.**
- **Exits.** With the universal branches excluded (sign-out, and two errors that are reachable from anywhere through root-level handlers), 6 of the 11 regions have a single functional exit. The other 5 have several, including the two largest.
- **The core.** Collapse each region to its door and look for cycles among the regions. Eight of the 11 regions, holding 96% of the states, form one cycle. Three stand outside it as one-way branches: the sign-out state and two side trips that return to rest.

That cycle is the app's **free navigation**. Once a session has started, users move between the task, its settings and a related mode in any order before signing out.

**What the theory adds.**
- **Excluding the hubs** was lifting, done by hand. Those branches belong on the root.
- **The 11 regions** are the largest single-entry groups below rest. Any other group with one door lies inside one of them (Theorem E1).
- **Multiple exits** are not a defect of the regions. Exits are the other half of the structure.
- **The next step** is to compute the carrier sets inside each region. That shows whether the regions can also carry their shared branches (they would then be ideal groups), or whether entry and exit structure disagree there, and what each option costs.
- **The free-navigation core** is not something a hierarchy can remove. A hierarchy can name it: one group over the eight regions, with the three one-way regions as its siblings. Rest enters that group through several of its doors, so the price of the name is entry leaks, one per extra door.

## What a tool would do

`rcm topology` does not exist yet. It would take a flat spec, and possibly a candidate hierarchy, and report:
- the universal branches, and the root-level lifting they allow;
- the dominator tree from a chosen rest state, its regions, and each region's functional exits;
- the strongly connected components, and the cycle among regions;
- the carrier sets, which pairs of them cross, and the branch cost and entry leaks of the candidate;
- for two candidate hierarchies, the cost vector of each.

## Open questions

- **A branch cost that respects guards.** Rules L1–L2 make lifting depend on branch order and guards. Carrier sets taken literally may miss branches that a small reordering would make liftable.
- **The choice of rest state.** Dominators depend on the root. Programs with several rest states (or none) need a rule, perhaps one dominator tree per rest state, or a virtual root.
- **Product patterns.** When do crossing carrier sets indicate a factorable product, and how near to a product must the graph be for parallel regions to pay?
- **Post-dominators.** For flows that have a natural end, the dominator tree of the reversed graph gives single-exit regions. Is the pair (dominators, post-dominators) the right description of a "corridor" in a cyclic GUI graph?

## References

From memory; to be checked.
- Lengauer and Tarjan, "A fast algorithm for finding dominators in a flowgraph", *TOPLAS* 1(1), 1979.
- Cooper, Harvey and Kennedy, "A simple, fast dominance algorithm", *Software Practice and Experience*, 2001.
- Hecht and Ullman, "Characterizations of reducible flow graphs", *JACM* 21(3), 1974.
- Tarjan, "Depth-first search and linear graph algorithms", *SIAM J. Computing* 1(2), 1972.
- Eades, Lin and Smyth, "A fast and effective heuristic for the feedback arc set problem", *IPL* 47(6), 1993.
- Gallai, "Transitiv orientierbare Graphen", *Acta Math. Acad. Sci. Hungar.* 18, 1967 (modular decomposition, for undirected graphs).
