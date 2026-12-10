# No frontend bundler, no framework, Node only for tests

The interface is finished HTML and JavaScript that the shell loads as it is (`frontendDist`). There is no bundler, no framework and no build step; Node is used only to run the tests of the adapter (`node --test`).

The interface needs nothing a build would produce. Without a build, what is in the repository is what runs.

## Considered Options

**A framework with a bundler** was rejected: it would add a build chain and dependencies to an interface that is finished HTML and JavaScript.

## Consequences

The adapter `app/ui/desktop.js` is the only file that knows the Tauri objects, so the interface runs against a replica of the shell in its test.
