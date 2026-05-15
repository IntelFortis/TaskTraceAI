# Built-in Tools Reference

## Shell

- name: `shell`
- input: `{"command": "..."}`
- behavior: executes shell command through sandbox

## File Tools

- `read_file`: read file content
- `write_file`: write or create file
- `edit_file`: replace first matching text segment

All file tools respect configured allowed directories.

## Web Tools

- `web_search`: search web results
- `web_fetch`: fetch URL text via HTTP

## Python Tool

- `python`: execute Python code in restricted sandbox

## Reasoning Control

- `think`: internal planning step without side effects
- `finish`: terminate task with summary

## Browser Tools (`--browser`)

- `browser_navigate`
- `browser_click`
- `browser_type`
- `browser_screenshot`
- `browser_get_text`
- `browser_evaluate`

## Desktop/Vision Tools

- `computer_use` (`--computer`)
- `computer_use_vision` (`--vision`)

## Safety Model

Risk levels are governed by permission mode:

- `auto`: run without prompts
- `review` / `confirm`: prompt on dangerous local actions
- `safe`: block dangerous actions
