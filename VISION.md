# PROJECT HADAR Vision
## The North Star

This repository is not trying to become a terminal toy, a pixel-art roguelike, or a grim incremental crawler.

PROJECT HADAR is aiming at a living-world RPG of unusual scope: a contiguous, authored, morally dense world with painterly pixel-art presentation, deep-time simulation, consequential narrative, and exploration that rewards observation rather than UI guidance.

The current simulation is the proving ground for that future game. It is not the destination.

When an implementation choice is unclear, this document outranks convenience.

---

## Target Experience

The target is a synthesis of several standards:

- **Stoneshard standard for visual direction:** painterly, high-detail pixel art with dramatic lighting, grounded palettes, dense environmental storytelling, expressive portraits, and UI that disappears whenever the world itself can communicate.
- **Rain World x Dwarf Fortress standard for simulation:** creatures, factions, weather, economy, and history operate on their own logic. The player enters a system already in motion.
- **Baldur's Gate 3 standard for consequence:** choices close doors, kill opportunities, reshape factions, and alter the future structurally rather than cosmetically.
- **The Witcher x A Song of Ice and Fire standard for world texture:** cultures, faiths, economies, wars, and myths are internally coherent and morally compromised.
- **Elden Ring x Crimson Desert standard for exploration:** geography carries meaning, verticality matters, secrets are actually hidden, and direction comes from observation rather than markers.
- **RDR2 x The Last of Us x The Witcher standard for emotional weight:** character, mechanics, and theme reinforce each other; quiet scenes matter as much as climactic ones; violence and death always have cost.

---

## Non-Negotiable Pillars

### 1. The world is alive before the player arrives

NPCs, creatures, factions, and settlements do not exist to wait for player interaction. They pursue survival, fear, territory, trade, belief, revenge, and adaptation on their own timelines.

### 2. Simulation exists to generate meaning, not noise

Emergence matters only when it produces legible consequences:

- predators reshape migration and settlement safety
- shortages alter trade, hunger, and political leverage
- weather and season change movement, risk, and color palette
- beliefs and traumas propagate through institutions, rituals, and violence
- history leaves physical marks on ruins, roads, borders, and memory

### 3. Authorship and simulation must reinforce each other

The world should not be an empty procgen field, and it should not be a static authored diorama either. Geography, cultures, ruins, and quest lines must be intentionally authored while still being governed by systemic pressures that keep the world alive.

### 4. Choice must carry structural consequence

Narrative choices are not reputation farming. They must change access, survival, alliances, memory, geography, succession, and possible futures. Reversibility should be rare.

### 5. Everything important has cost

Power, travel, safety, violence, magic, comfort, and knowledge must have resource cost, social cost, bodily cost, or historical cost. Friction is part of the texture.

### 6. Lore is world-state, not flavor text

Lore should come from architecture, relics, ritual, testimony, scars, records, contradictions, and political memory. It must explain why systems are shaped the way they are.

---

## Architectural Consequences

These are the practical standards this vision imposes on architecture and data modeling.

### World Model

- The world state must support persistence, provenance, and irreversible consequence.
- History cannot be a flat event list alone; it needs actors, places, causes, and material aftermath.
- Systems should prefer simulation outputs that other systems can consume over one-off scripted resolutions.
- The player should be modeled as an actor inside the same world rules wherever feasible, not as a privileged exception path.

### AI and Ecology

- Creatures and NPCs need motives, memory, fear, territory, and changing relationships to locations and other actors.
- Group behavior should support cascade effects: panic, pursuit, morale collapse, revenge, imitation, and learned caution.
- Ecology should connect terrain, weather, food, migration, disease, and settlement pressure rather than isolating them into separate feature silos.

### Narrative and Quest Design

- Dialogue and quest state must be able to reference world state, ideological alignment, prior witness, social memory, and irreversible losses.
- Companion systems should model witnessed events and changing judgment, not just giftable approval scores.
- Branching content must be authored around mutually exclusive outcomes, not collapsed back into the same endpoint.

### Geography and Exploration

- Locations need identity, verticality, historical layering, and ecological coherence.
- Discovery systems should privilege clues, landmarks, rumors, map fragments, and spatial reasoning over objective markers.
- Traversal must respect weather, fatigue, danger, and terrain friction.

### Presentation

- Rendering, lighting, weather, and time systems must preserve the painterly, heavy visual language instead of defaulting to bright, clean abstraction.
- UI should expose only what the player could plausibly infer, unless clarity or accessibility demands otherwise.

---

## What This Repository Should Do Right Now

In the current Python simulation phase, this vision translates into a few immediate rules:

- Keep the simulation and rendering layers separable so the world model can graduate beyond the terminal prototype.
- Preserve determinism, inspectability, and causal traceability so authored narrative can later interrogate simulation history.
- Prefer data structures that can survive expansion into characters, settlements, factions, economy, ecology, and narrative memory without being rewritten from scratch.
- Avoid features that only improve player convenience if they make the world behave less like an independent system.
- Treat lore, economy, ecology, and politics as connected state, not as isolated modules with decorative cross-links.

---

## Decision Filter

Before adding a feature, data model, or architectural layer, ask:

1. Does this create emergence, or does it only fake it?
2. Does this model world behavior, or only player service?
3. Does this add texture, friction, wear, contradiction, or history?
4. Does this impose cost somewhere meaningful?
5. Can this produce a story the developers did not explicitly script?

If the answer is mostly no, the feature is probably off-target.

---

## Explicitly Not

PROJECT HADAR is not:

- a power fantasy with grim aesthetics
- a morality slider disguised as narrative choice
- a world that idles until the player arrives
- a death loop where loss is trivial
- a lore skin pasted over disconnected mechanics
- a checklist of references without a coherent worldview

---

## Final Rule

If a proposed system makes the world more convenient but less alive, reject it.

If a proposed system makes the world harsher, stranger, more coherent, and more capable of producing stories the team did not write in advance, it is moving in the right direction.
