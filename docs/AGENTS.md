# Workspace Rules — 3mOhm Cell Short Circuit Test Automation

Follow these permanent instructions for every task in this repository:

1. **Read `CODEMAP.md` First**: Always read `CODEMAP.md` before searching or editing Python files so you follow the 5-file modular architecture, hardware interface contract, and safety invariants.
2. **Code & UI Strictly in English**: Keep all source code, GUI labels, buttons, dialogs, log messages, Excel headers, and code comments strictly in English.
3. **Final Replies in Bahasa Melayu**: Every time you finish a task, bug fix, or code edit, ALWAYS write your final explanation and summary of changes to the user in clear, natural **Bahasa Melayu** (keep technical terms like GPIB, MOSFET, `main_gui.py`, or variable/function names in English).
4. **Git Commit Exclusions**: NEVER commit or push `build_exe.bat`, the `CellShortAutomation_App/` folder, or `settings.json` to GitHub. Always keep them ignored/excluded.

## File Size, Modularity & Refactoring Failsafes
- **1,000-Line Limit:** Keep individual source files **under 1,000 lines** whenever feasible. When a file approaches or exceeds 1,000 lines, extract cohesive blocks into a new dedicated module instead of growing the monolith.
- **No Unsolicited Splits:** Do **not** perform large file splits or structural refactoring during minor bug fixes or small UI edits. Propose the split first and only execute it when explicitly approved.
- **Separate Refactor from Features:** Never mix structural extraction with new features or logic changes in the same pass. Perform a pure move first (zero behavior change), verify tests pass, then add new features in a separate step.
- **Git Checkpoint First:** Before any multi-file refactor or module split, ensure the working tree is clean or remind/create a pre-refactor Git checkpoint commit so changes can be rolled back cleanly.
- **Backward-Compatible Re-Exports:** When moving classes or functions to a new module, leave temporary re-export imports in the original file if other modules still reference the old path, and guard against circular imports.
- **Mandatory Verification Gate:** After any split or refactor:
  1. Update `CODEMAP.md` to reflect all new or moved modules.
  2. Ensure new modules use explicit static imports so PyInstaller (`build_exe.bat`) bundles them cleanly.
  3. Run the full test suite (`python -B tests\test_smoke.py`) and confirm **100% pass (`OK`)** with zero `__pycache__` generated before declaring completion.
  
  - **Logic-Only Smoke Tests:** Keep `tests/test_smoke.py` focused strictly on core logic flow (imports, dialog instantiation without crashes, `settings.json` load/save compatibility, SCPI command order/readback, CSV scaling, and safety cutoffs). Do **not** assert brittle UI button text, tooltip strings, or layout wording.