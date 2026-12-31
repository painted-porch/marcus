# Utilities

Maintenance and setup utilities for managing Marcus projects and boards.

## Tools Overview

| Tool | Purpose | Safety |
|------|---------|--------|
| `clear_board.py` | Clear all tasks from Kanban board | ⚠️ Destructive |
| `delete_projects.py` | Remove Marcus projects (all or selected) | ⚠️ Destructive |
| `run_through_board.py` | Process tasks through board | ⚠️ Modifies state |
| `setup_marcus_project.sh` | Initial Marcus project setup | ✅ Safe |

## Quick Reference

### Clean Slate
```bash
# Remove all projects and clear board
python delete_projects.py
python clear_board.py
```

### Setup
```bash
# Initial Marcus setup
./setup_marcus_project.sh
```

## Detailed Tool Documentation

### clear_board.py ⚠️

Removes all tasks from a Kanban board, providing a clean slate for testing.

**⚠️ WARNING**: This is destructive and cannot be undone!

**Features**:
- Removes all tasks from board
- Clears all columns (To Do, In Progress, Done)
- Supports dry-run mode
- Requires confirmation

**Usage**:
```bash
# Dry run (shows what would be deleted)
python clear_board.py --dry-run

# Interactive mode with confirmation
python clear_board.py

# Force clear without confirmation (dangerous!)
python clear_board.py --force

# Clear specific board
python clear_board.py --board-name "Test Board"

# Clear board by ID
python clear_board.py --board-id 12345
```

**Output Example**:
```
=== CLEAR BOARD UTILITY ===
Board: Marcus Development Board
Tasks found: 47

⚠️  This will delete ALL 47 tasks from the board!
This action CANNOT be undone!

Proceed? [yes/no]: yes

Deleting tasks:
  ✓ Deleted task_1: Setup project structure
  ✓ Deleted task_2: Configure database
  ...
  ✓ Deleted task_47: Final deployment

✅ Successfully deleted 47 tasks
Board is now empty
```

**When to Use**:
- Starting fresh experiment
- Cleaning up after failed tests
- Resetting development environment
- Before major project changes

**Best Practices**:
- Always use `--dry-run` first
- Export board state before clearing (if needed)
- Coordinate with team before clearing shared boards
- Consider archiving completed work first

---

### delete_projects.py ⚠️

Removes projects from Marcus, with options to delete all or select specific projects.

**⚠️ WARNING**: This is destructive and cannot be undone!

**Features**:
- Interactive project selection
- Delete all projects or choose specific ones
- Flexible selection syntax (numbers, ranges, combinations)
- Safety confirmations before deletion
- Lists all projects before selection

**Usage**:
```bash
# Show help and usage
python delete_projects.py --help

# Interactive selection mode (recommended)
python delete_projects.py --select

# Delete all projects with confirmation
python delete_projects.py

# Delete all without confirmation (dangerous!)
python delete_projects.py --yes
```

**Selection Examples**:
```bash
# Start selection mode
python delete_projects.py --select
```

**Output Example (Selection Mode)**:
```
🗑️  Project Deletion Tool
==================================================
🔍 Checking Planka availability...
✅ Planka is available

📋 Fetching all projects...
✅ Found 3 projects

📋 Select projects to delete:
==================================================
  1. Task Management API (ID: abc123)
  2. Calculator Demo (ID: def456)
  3. Test Project (ID: ghi789)

==================================================
Selection options:
  • Enter numbers: 1 3 5
  • Enter ranges: 1-3
  • Combine: 1 3-5 7
  • Enter 'all' to delete all projects
  • Enter 'cancel' or 'q' to quit
==================================================

Your selection: 1 3

✅ You selected 2 project(s):
   • Task Management API
   • Test Project

⚠️  WARNING: You are about to delete 2 project(s)!
This action cannot be undone and will delete:
  • Selected projects
  • All boards within projects
  • All cards/tasks
  • All associated data

Type 'DELETE' to confirm (case-sensitive): DELETE

🗑️  Deleting 2 project(s)...
   ✅ Deleted: Task Management API (ID: abc123)
   ✅ Deleted: Test Project (ID: ghi789)

==================================================
✅ Successfully deleted 2 projects
🎯 Planka cleanup complete!
```

**When to Use**:
- Cleaning up specific test projects
- Removing old or failed experiments
- Selectively deleting projects while keeping others
- Complete reset (delete all mode)

**Best Practices**:
- Use `--select` mode for surgical deletion
- Review project list carefully before selection
- Type 'DELETE' confirmation exactly (case-sensitive)
- Consider using `manage_projects_interactive.py` for more complex filtering
- Coordinate with team on shared instances

---

### run_through_board.py ⚠️

Processes tasks through the Kanban board, simulating or executing workflow.

**Features**:
- Simulates task progression
- Can auto-complete tasks
- Tracks task lifecycle
- Generates metrics

**Usage**:
```bash
# Simulate task progression
python run_through_board.py --simulate

# Actually process tasks
python run_through_board.py

# Process specific number of tasks
python run_through_board.py --count 5

# Process until specific task
python run_through_board.py --until task_10

# Auto-complete tasks
python run_through_board.py --auto-complete

# Generate report
python run_through_board.py --report output.json
```

**Output Example**:
```
=== RUN THROUGH BOARD ===
Board: Test Project Board
Tasks available: 12

Processing tasks:
  task_1: Setup project → In Progress → Done (2.3s)
  task_2: Configure DB → In Progress → Done (1.8s)
  task_3: Create models → In Progress → Done (3.1s)
  ...

✅ Processed 5 tasks
   Average time: 2.4s per task
   Success rate: 100%
```

**When to Use**:
- Testing board workflows
- Validating task dependencies
- Generating test data
- Performance testing

---

### setup_marcus_project.sh ✅

Initial setup script for Marcus project environment.

**Features**:
- Installs dependencies
- Configures environment
- Sets up directory structure
- Validates setup

**Usage**:
```bash
# Basic setup
./setup_marcus_project.sh

# Setup with custom Python version
./setup_marcus_project.sh --python python3.11

# Skip dependency installation
./setup_marcus_project.sh --no-deps

# Setup for development
./setup_marcus_project.sh --dev
```

**What It Does**:
1. Creates virtual environment
2. Installs Python dependencies
3. Sets up configuration files
4. Creates necessary directories
5. Validates Marcus installation
6. Configures MCP server

**Output Example**:
```
=== MARCUS PROJECT SETUP ===

[1/6] Creating virtual environment...
  ✓ Virtual environment created at venv/

[2/6] Installing dependencies...
  ✓ Installed core dependencies
  ✓ Installed dev dependencies

[3/6] Setting up configuration...
  ✓ Created .env file
  ✓ Configured MCP server

[4/6] Creating directories...
  ✓ Created logs/
  ✓ Created data/

[5/6] Validating installation...
  ✓ Marcus importable
  ✓ MCP server accessible

[6/6] Final checks...
  ✓ All checks passed

✅ Setup complete!
   Activate environment: source venv/bin/activate
   Run Marcus: python -m marcus
```

**When to Use**:
- First-time Marcus installation
- Setting up development environment
- After cloning repository
- Resetting environment

---

## Common Workflows

### Fresh Start Workflow

```bash
# 1. Clean everything
python delete_projects.py --select  # Choose specific projects
# OR
python delete_projects.py           # Delete all with confirmation
python clear_board.py --dry-run          # Preview
python clear_board.py                    # Confirm and clear
```

### Development Environment Setup

```bash
# 1. Initial setup
./setup_marcus_project.sh --dev

# 2. Test workflow
python run_through_board.py --simulate
```

### Experiment Preparation

```bash
# 1. Clean slate
python delete_projects.py
python clear_board.py
```

## Safety Guidelines

### Before Using Destructive Tools

**ALWAYS**:
1. Run with `--dry-run` first
2. Review what will be deleted
3. Backup important data
4. Coordinate with team
5. Double-check board/project names

**NEVER**:
1. Use `--force` in production
2. Clear shared boards without notice
3. Delete without verification
4. Skip backups for important work

### Confirmation Prompts

Most destructive tools require confirmation:
```
Proceed? [yes/no]:
```

You must type **exactly** `yes` to proceed. Any other input (including `y`, `Yes`, `YES`) will abort.

### Dry Run Mode

Always available for destructive operations:
```bash
--dry-run    # Shows what would happen without doing it
```

## Error Handling

### "Board not found"
- Verify board name/ID is correct
- Check Marcus MCP server connection
- Ensure board exists in Kanban system

### "Permission denied"
- Check credentials in environment
- Verify board access permissions
- Ensure MCP server is running with correct auth

### "Project creation failed"
- Check spec file format
- Verify template exists
- Ensure board provider is available
- Review logs for specific error

## Environment Variables

Required for most utilities:

```bash
# Kanban board configuration
export KANBAN_URL="https://your-kanban.com"
export KANBAN_TOKEN="your_token_here"

# Marcus configuration
export MARCUS_CONFIG_PATH="/path/to/config"
export MARCUS_LOG_LEVEL="INFO"
```

See `example_project_description.txt` for project spec templates.

## Requirements

- Python 3.8+
- Marcus MCP server running
- Kanban board access
- Appropriate permissions for destructive operations
- Bash shell (for .sh scripts)

## Support

For utility issues:
- Check tool-specific `--help` output
- Review error messages carefully
- Ensure environment variables are set
- Verify Marcus MCP server is operational
- See main dev-tools/README.md for general troubleshooting
