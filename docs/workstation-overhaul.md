# Workstation navigation and analytical workflows

## Start and use

Run `.\start-flagship.ps1` from the checkout. Open **Overview** and expand **Customize workspaces**. Shortcuts are saved per browser. Ctrl/⌘ K searches pages, named financial engineering workbenches, loaded catalogue symbols and actions. Browser Back and Forward move between workstation pages. The learning lab remains the default entry point.

For a repeatable research walkthrough, choose **Data → Terminal historical data source → Synthetic · seeded demo**. Open **Research**, choose a 20-, 70- or 250-session chart window, and use the inspection slider with the arrow keys. The readout gives the dated OHLC and volume. **Test a strategy** carries the instrument into the editor. Check capital, costs and allocation before selecting **Run backtest**. The result records its dataset version. Changing a chart window changes only the display.

## Architecture and capability matrix

The active checkout is the flagship-financial-engineering-system remote. The sibling terminal and terminal-v2 checkouts and the financial-engineering source snapshot are historical references. See the [learning system inventory](learning-system-audit.md) for migration relationships and module-level gaps.

| Workspace | Contract and state owner | Verification in this pass |
| --- | --- | --- |
| Shell and Overview | React terminal owns navigation, search and selection. The launcher stores only page names in a separate versioned browser preference. | Edge tested persisted pins, palette selection, browser Back and narrow-screen overflow. |
| Data, Research, Strategies, Backtests | Web selects a source. Gateway serves instrument history and submits the strategy snapshot and dataset ID to the quant worker. The chart scales volume to the selected sample. | Edge selected seeded history, inspected adjacent sessions and completed a gateway backtest. Quant tests cover timing, transaction costs, corporate actions and cash reconciliation. |
| Learning lab and derivatives | Python owns pricing. The lab stores dated notebook entries and exports immutable engine results. A related-workbench link opens derivatives research. | Isolated Edge run exercised scenario controls, numerical comparison, assessment, export and exact replay. Cross-workbench experiment parameter transfer remains open. |
| Personal portfolio and research | Gateway passes imports to the Python ledger. Dated portfolio studies supply risk, regime, pairs and pricing workbenches. | Synthetic statement, holdings and cash reconciliation, four workbench transfers, incomplete-data refusal, engine restart and report export passed. Real Groww account connectivity was outside this test. |
| Allocation, paper deployment, India manual and other project workspaces | Existing scoped workspaces retain their state and execution rules. Frozen paper deployment is documented in [paper trading](paper-trading.md). | Routes inspected. This pass did not exercise every deployment, provider or manual journal flow. |

## Interface conventions

The launcher uses the existing terminal typography, compact panels, named controls and visible keyboard focus. Shortcuts wrap into one column on narrow screens. The chart exposes the same dated values to keyboard and pointer users. Daily price change and momentum reuse the terminal sign-color helper. Data identity appears beside the chart, and the seeded source receives an explicit demo badge. Empty research results are represented by actual saved-run counts.

## Verification and evidence

Run the web tests and TypeScript check from apps/web, followed by the Vinext production build. Run the gateway tests from the repository root. For the new browser check, start the local stack, set Q21_WEB_PORT to the frontend port, and run `node apps/web/scripts/verify-workstation.mjs`. Set Q_PLAYWRIGHT_MODULE when using a bundled Playwright installation. The test uses Edge with a fresh profile, blocks unrelated API access, and allows the explicit synthetic history and backtest requests. Run the learning and personal-portfolio acceptance scripts separately with the development server stopped because each starts its own isolated Vite and gateway processes.

[Baseline](evidence/workstation/overview-before.png) · [Desktop](evidence/workstation/overview-desktop.png) · [Mobile](evidence/workstation/overview-mobile.png) · [Seeded history](evidence/workstation/seeded-history.png)

## Remaining work in priority order

1. Carry immutable experiment IDs and compatible input mappings from learning records into research projects. Verify replay after editing the originating note.
2. Extend the command center from saved workspace shortcuts to configurable analytical panels. Define each panel's data source, timestamp and empty state before exposing it.
3. Measure route-load time and chart interaction latency on representative portfolios. Add keyboard and screen-reader coverage across the remaining module grids, dialogs and charts.
4. Unify workspace-specific filters and URL context where semantics match. Route history currently tracks pages. A historical URL alone does not reconstruct a selected instrument or private portfolio snapshot.

The implementation uses installed React components, Lucide, the Sites build and bundled Playwright. No Figma file was supplied. Reproduction of a specific visual design would benefit from a reference file and examples of the user's most frequent daily workflows.
