#!/bin/bash

# Vivado Bitstream Programming Script
# Simple script to program FPGA bitstream files using Vivado

set -e  # Exit on any error

# Configuration
SCRIPT_NAME=$(basename "$0")
VERBOSE=false
DRY_RUN=false
BITSTREAM=""
DEVICE=""
HW_TARGET=""

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Help function
show_help() {
    cat << EOF
$SCRIPT_NAME - Vivado FPGA Bitstream Programming Tool

USAGE:
    $SCRIPT_NAME -b <bitstream> [OPTIONS]

REQUIRED:
    -b, --bitstream <file>   Bitstream file (.bit) to program

OPTIONS:
    -d, --device <device>    Target device name (optional, auto-detect if not specified)
    -t, --target <target>    Hardware target (optional, uses first available)
    -v, --verbose            Enable verbose output
    -n, --dry-run           Show TCL script without executing
    -h, --help              Show this help message

EXAMPLES:
    # Basic programming
    $SCRIPT_NAME -b design.bit

    # Program specific device with verbose output
    $SCRIPT_NAME -b design.bit -d xc7a35t_0 -v

    # Dry run to see generated TCL script
    $SCRIPT_NAME -b design.bit -n

NOTES:
    - Requires Vivado to be installed and in PATH
    - Automatically detects connected hardware if device not specified
    - Works with .bit files for SRAM programming

EOF
}

# Parse command line arguments
parse_args() {
    while [[ $# -gt 0 ]]; do
        case $1 in
            -b|--bitstream)
                BITSTREAM="$2"
                shift 2
                ;;
            -d|--device)
                DEVICE="$2"
                shift 2
                ;;
            -t|--target)
                HW_TARGET="$2"
                shift 2
                ;;
            -v|--verbose)
                VERBOSE=true
                shift
                ;;
            -n|--dry-run)
                DRY_RUN=true
                shift
                ;;
            -h|--help)
                show_help
                exit 0
                ;;
            *)
                log_error "Unknown option: $1"
                show_help
                exit 1
                ;;
        esac
    done
}

# Validate inputs
validate_inputs() {
    if [[ -z "$BITSTREAM" ]]; then
        log_error "Bitstream file not specified. Use -b option."
        exit 1
    fi

    if [[ ! -f "$BITSTREAM" ]]; then
        log_error "Bitstream file not found: $BITSTREAM"
        exit 1
    fi

    # Check file extension
    if [[ "${BITSTREAM##*.}" != "bit" ]]; then
        log_warning "File doesn't have .bit extension. Proceeding anyway..."
    fi

    # Check if vivado is available
    if ! command -v vivado &> /dev/null; then
        log_error "Vivado not found in PATH. Please ensure Vivado is installed and sourced."
        exit 1
    fi
}

# Create TCL programming script
create_tcl_script() {
    local tcl_script="/tmp/vivado_program_${RANDOM}.tcl"
    
    cat > "$tcl_script" << EOF
# Vivado TCL script for bitstream programming
puts "Starting Vivado Hardware Manager..."

# Open hardware manager
open_hw_manager

# Connect to hardware server
puts "Connecting to hardware server..."
connect_hw_server -allow_non_jtag

# Open hardware target
puts "Opening hardware target..."
EOF

    if [[ -n "$HW_TARGET" ]]; then
        echo "open_hw_target {$HW_TARGET}" >> "$tcl_script"
    else
        echo "open_hw_target" >> "$tcl_script"
    fi

    cat >> "$tcl_script" << EOF

# Get hardware devices
set hw_devices [get_hw_devices]
puts "Available devices: \$hw_devices"

EOF

    if [[ -n "$DEVICE" ]]; then
        cat >> "$tcl_script" << EOF
# Use specified device
set target_device [get_hw_devices $DEVICE]
if {\$target_device eq ""} {
    puts "ERROR: Device '$DEVICE' not found"
    exit 1
}
EOF
    else
        cat >> "$tcl_script" << EOF
# Use first available device
set target_device [lindex \$hw_devices 0]
if {\$target_device eq ""} {
    puts "ERROR: No hardware devices found"
    exit 1
}
puts "Using device: \$target_device"
EOF
    fi

    cat >> "$tcl_script" << EOF

# Set bitstream file
puts "Programming with bitstream: $BITSTREAM"
set_property PROGRAM.FILE {$BITSTREAM} \$target_device

# Program the device
puts "Programming device..."
program_hw_devices \$target_device

# Verify programming
puts "Verifying programming..."
refresh_hw_device \$target_device

# Check if device is programmed
set programmed [get_property PROGRAM.FILE \$target_device]
if {\$programmed ne ""} {
    puts "SUCCESS: Device programmed successfully"
} else {
    puts "WARNING: Could not verify programming status"
}

# Close connections
puts "Closing connections..."
close_hw_target
disconnect_hw_server
close_hw_manager

puts "Programming complete!"
EOF

    echo "$tcl_script"
}

# Execute programming
program_vivado() {
    log_info "Creating TCL programming script..."
    local tcl_script=$(create_tcl_script)
    
    if [[ "$VERBOSE" == true ]]; then
        log_info "Generated TCL script:"
        cat "$tcl_script"
        echo
    fi
    
    if [[ "$DRY_RUN" == true ]]; then
        log_warning "DRY RUN: TCL script created at $tcl_script"
        log_warning "Would execute: vivado -mode batch -source $tcl_script"
        return 0
    fi
    
    log_info "Starting Vivado programming..."
    
    if [[ "$VERBOSE" == true ]]; then
        vivado -mode batch -source "$tcl_script"
    else
        vivado -mode batch -source "$tcl_script" > /dev/null 2>&1
    fi
    
    local exit_code=$?
    
    # Clean up
    rm -f "$tcl_script"
    
    if [[ $exit_code -eq 0 ]]; then
        log_success "Bitstream programming completed successfully!"
    else
        log_error "Programming failed with exit code: $exit_code"
        exit $exit_code
    fi
}

# Main function
main() {
    log_info "Vivado Bitstream Programmer"
    
    parse_args "$@"
    validate_inputs
    program_vivado
}

# Run main function if script is executed directly
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi