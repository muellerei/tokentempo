# The JSON contract is in English

Fixed names and values in every JSON output and every MCP tool are English. Text for people still follows the setting `language` (`i18n.py`). Examples: `lage` became `level`, `lagen` became `levels`, a missing field in an old line of `guard-log.jsonl` is `missing`, a role without `agentType` is `unknown`, a costs item without a feature branch has `feature: null` and is told apart by `kind` (`no_feature`, `no_branch`), and the `note` of `--reserve` is a fixed English text.

The names break outside readers (agents, the skill, other projects' rules) once the tool is published, and renaming them costs only one machine today. Decided before the first release for that reason.

Details that follow from it:

- **`missing` instead of `unknown` for the placeholder.** `unknown` is already a real value in `guard-log.jsonl` (the family when the model cannot be determined, the status of a budget without a fresh observation). The same word for absent fields would merge two meanings.
- **Grouping in `costs`** changes from `(project, label)` to `(project, kind, branch)`, because with `feature: null` the two special cases would otherwise fall together.
- **Versions.** `budget --json` and `budget.json`, `guard-stats --json` and `tokentempo json` go to `version: 2`; `doctor --json` changes nothing and stays at 1. A `budget.json` with a foreign version counts as `unknown` instead of being read wrongly. `reserve` gets its own version constant, also 2.
- **Numbers without floating point residue.** Weighted tokens are whole numbers (for example `rhythm.matrix` from the logs, `weighted`, `total_weighted`); rhythm values from own measurements have two decimals. Rounding happens at output only, sums use the unrounded values, so a sum of rounded items may differ from `total_weighted` by a few units.

## Considered Options

**Keeping the German names** was rejected: after publication every rename breaks users and third-party readers.

**`unknown` as the placeholder** was rejected, see above.

**A text such as "without feature" in `feature`** was rejected: it is German text in a fixed field of an English contract, and the distinction already exists in `kind`.

## Consequences

Readers of the old names have to move along, among them the skill and the director rules of other projects. The contract lives in [the CLI reference](../cli.md).
