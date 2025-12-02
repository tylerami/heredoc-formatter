#!/usr/bin/env python3
"""
Terraform Heredoc Formatter

A CLI tool to convert secrets files to Terraform-compatible heredoc format.
Handles multi-line values containing \\n escape sequences by converting them
to proper heredoc syntax.

Usage:
    python heredoc_formatter.py format [filename]   # Convert to heredoc format
    python heredoc_formatter.py validate [filename] # Check if file needs formatting
"""

import argparse
import re
import sys
from dataclasses import dataclass
from typing import Optional


@dataclass
class SecretEntry:
    """Represents a parsed key-value pair from the secrets file."""
    key: str
    value: str
    raw_line: str


def parse_secrets_file(filepath: str) -> tuple[list[SecretEntry], list[str]]:
    """
    Parse a secrets file and extract key-value pairs.
    
    Handles various edge cases:
    - Standard: key = "value"
    - JSON with unescaped quotes: key = "{"type":"value"}"
    - Multi-line values spanning actual lines
    
    Returns:
        Tuple of (list of SecretEntry objects, list of non-matching lines to preserve)
    """
    entries: list[SecretEntry] = []
    preserved_lines: list[tuple[int, str]] = []
    
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    
    lines = content.split('\n')
    line_idx = 0
    
    while line_idx < len(lines):
        line = lines[line_idx]
        stripped = line.strip()
        
        # Skip empty lines and comments
        if not stripped or stripped.startswith('#'):
            preserved_lines.append((line_idx, line))
            line_idx += 1
            continue
        
        # Match key = " at the start of a line
        key_match = re.match(r'^([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*"', stripped)
        if key_match:
            key = key_match.group(1)
            rest = stripped[len(key_match.group(0)):]
            
            # Check if the line ends with a quote (single-line value)
            if rest.endswith('"'):
                # Extract value: everything from after opening quote to before closing quote
                value = rest[:-1]
                entries.append(SecretEntry(key=key, value=value, raw_line=line))
                line_idx += 1
            else:
                # Multi-line value: accumulate until we find a line ending with "
                accumulated = rest
                start_line = line_idx
                line_idx += 1
                
                while line_idx < len(lines):
                    next_line = lines[line_idx]
                    if next_line.rstrip().endswith('"'):
                        accumulated += '\n' + next_line.rstrip()[:-1]
                        line_idx += 1
                        break
                    accumulated += '\n' + next_line
                    line_idx += 1
                
                entries.append(SecretEntry(
                    key=key, 
                    value=accumulated, 
                    raw_line='\n'.join(lines[start_line:line_idx])
                ))
        else:
            preserved_lines.append((line_idx, line))
            line_idx += 1
    
    return entries, preserved_lines


def needs_heredoc(value: str) -> bool:
    """
    Determine if a value requires heredoc formatting.
    
    A value needs heredoc if it contains:
    - Literal \\n escape sequences (representing newlines)
    - Actual newline characters
    - Very long lines that benefit from multi-line display
    """
    # Check for literal \n escape sequences (not already actual newlines)
    if '\\n' in value:
        return True
    # Check for actual newlines
    if '\n' in value:
        return True
    return False


def generate_unique_delimiter(value: str, base: str = "EOT") -> str:
    """
    Generate a unique heredoc delimiter that doesn't appear in the value.
    """
    delimiter = base
    counter = 0
    expanded = value.replace('\\n', '\n')
    
    while delimiter in expanded:
        counter += 1
        delimiter = f"{base}{counter}"
    
    return delimiter


def expand_escape_sequences(value: str) -> str:
    """
    Expand escape sequences in a string value.
    Handles \\n -> newline, \\t -> tab, \\\\ -> backslash, etc.
    """
    result = []
    i = 0
    while i < len(value):
        if value[i] == '\\' and i + 1 < len(value):
            next_char = value[i + 1]
            if next_char == 'n':
                result.append('\n')
                i += 2
            elif next_char == 't':
                result.append('\t')
                i += 2
            elif next_char == 'r':
                result.append('\r')
                i += 2
            elif next_char == '\\':
                result.append('\\')
                i += 2
            elif next_char == '"':
                result.append('"')
                i += 2
            else:
                # Keep unknown escape sequences as-is
                result.append(value[i])
                i += 1
        else:
            result.append(value[i])
            i += 1
    
    return ''.join(result)


def format_as_heredoc(key: str, value: str) -> str:
    """
    Format a key-value pair as Terraform heredoc syntax.
    
    Uses <<-DELIMITER for indented heredoc (strips leading whitespace).
    """
    delimiter = generate_unique_delimiter(value)
    expanded_value = expand_escape_sequences(value)
    
    # Remove trailing newline if present (heredoc adds one implicitly)
    if expanded_value.endswith('\n'):
        expanded_value = expanded_value[:-1]
    
    return f'{key} = <<-{delimiter}\n{expanded_value}\n{delimiter}'


def format_as_quoted(key: str, value: str) -> str:
    """
    Format a key-value pair as a standard quoted string.
    """
    return f'{key} = "{value}"'


def format_entry(entry: SecretEntry) -> str:
    """
    Format a single secret entry, choosing heredoc or quoted format as appropriate.
    """
    if needs_heredoc(entry.value):
        return format_as_heredoc(entry.key, entry.value)
    return format_as_quoted(entry.key, entry.value)


def format_file(filepath: str) -> str:
    """
    Process an entire secrets file and return formatted output.
    """
    entries, preserved_lines = parse_secrets_file(filepath)
    
    # Build output maintaining relative ordering
    output_parts: list[str] = []
    entry_idx = 0
    preserved_idx = 0
    
    # Simple approach: format all entries in order, then add blank lines between
    formatted_entries: list[str] = []
    for entry in entries:
        formatted_entries.append(format_entry(entry))
    
    # Join with blank lines to maintain readability
    return '\n\n'.join(formatted_entries) + '\n'


def validate_file(filepath: str) -> tuple[bool, list[str]]:
    """
    Validate a secrets file and identify entries needing heredoc formatting.
    
    Returns:
        Tuple of (is_valid, list of keys needing formatting)
    """
    entries, _ = parse_secrets_file(filepath)
    
    keys_needing_format: list[str] = []
    for entry in entries:
        if needs_heredoc(entry.value):
            keys_needing_format.append(entry.key)
    
    is_valid = len(keys_needing_format) == 0
    return is_valid, keys_needing_format


def cmd_format(args: argparse.Namespace) -> int:
    """Handle the 'format' subcommand."""
    filepath = args.file
    
    try:
        output = format_file(filepath)
        
        if args.output:
            with open(args.output, 'w', encoding='utf-8') as f:
                f.write(output)
            print(f"Formatted output written to: {args.output}", file=sys.stderr)
        else:
            print(output, end='')
        
        return 0
    except FileNotFoundError:
        print(f"Error: File not found: {filepath}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_validate(args: argparse.Namespace) -> int:
    """Handle the 'validate' subcommand."""
    filepath = args.file
    
    try:
        is_valid, keys_needing_format = validate_file(filepath)
        
        if is_valid:
            print(f"✓ {filepath}: All values are properly formatted.")
            return 0
        else:
            print(f"✗ {filepath}: {len(keys_needing_format)} value(s) need heredoc formatting:")
            for key in keys_needing_format:
                print(f"  - {key}")
            return 1
    except FileNotFoundError:
        print(f"Error: File not found: {filepath}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def main() -> int:
    """Main entry point for the CLI."""
    parser = argparse.ArgumentParser(
        description="Format secrets files for Terraform heredoc compatibility.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s format                      # Format input.txt to stdout
  %(prog)s format secrets.txt          # Format secrets.txt to stdout
  %(prog)s format secrets.txt -o out.tfvars  # Format to file
  %(prog)s validate secrets.txt        # Check if formatting is needed
"""
    )
    
    subparsers = parser.add_subparsers(dest='command', help='Available commands')
    
    # Format subcommand
    format_parser = subparsers.add_parser(
        'format', 
        help='Convert secrets file to Terraform heredoc format'
    )
    format_parser.add_argument(
        'file',
        nargs='?',
        default='input.txt',
        help='Input file to format (default: input.txt)'
    )
    format_parser.add_argument(
        '-o', '--output',
        help='Output file (default: stdout)'
    )
    format_parser.set_defaults(func=cmd_format)
    
    # Validate subcommand
    validate_parser = subparsers.add_parser(
        'validate',
        help='Check if a secrets file needs heredoc formatting'
    )
    validate_parser.add_argument(
        'file',
        nargs='?',
        default='input.txt',
        help='Input file to validate (default: input.txt)'
    )
    validate_parser.set_defaults(func=cmd_validate)
    
    args = parser.parse_args()
    
    if args.command is None:
        parser.print_help()
        return 0
    
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())

