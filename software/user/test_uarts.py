#!/usr/bin/env python3
#
# This file is part of LitePCIe-Acorn-UARTs.
#
# Copyright (c) 2025 Enjoy-Digital <enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import argparse
import serial
from statistics import mean, stdev
import time
import threading
import os

# test_uart ----------------------------------------------------------------------------------------

def test_uart(port,
    baudrate    = 1_000_000,
    data_length = 992,  # Configurable length in bytes
    num_tests   = 100,
):
    """
    Test UART transmission speed and reliability with random data.

    Args:
        port (str): Serial port (e.g., '/dev/ttyUSB0').
        baudrate (int): Target baud rate in bps (default: 1,000,000).
        data_length (int): Length of random test data in bytes (default: 992).
        num_tests (int): Number of test iterations (default: 100).
    """
    # Generate random test data once (reused across tests for consistency)
    test_data = os.urandom(data_length)

    try:
        # Open serial port with a reasonable timeout
        ser = serial.Serial(
            port     = port,
            baudrate = baudrate,
            bytesize = serial.EIGHTBITS,
            parity   = serial.PARITY_NONE,
            stopbits = serial.STOPBITS_ONE,
            timeout  = 1.0
        )

        # Verify configuration
        if ser.baudrate != baudrate:
            raise ValueError(f"Requested baudrate {baudrate} not supported by hardware!")

        bytes_per_test      = len(test_data)
        total_bits_per_test = bytes_per_test * 10  # 8 data + 1 start + 1 stop bit
        errors              = 0
        tx_times            = []

        # Warm-up: Stabilize connection
        ser.write(test_data)
        ser.read(bytes_per_test)  # Clear buffer

        # Main test loop
        for _ in range(num_tests):
            ser.flush()  # Clear buffers to avoid stale data
            start_time = time.time()
            ser.write(test_data)
            received = b""
            bytes_read = 0
            while bytes_read < bytes_per_test:  # Ensure full read
                chunk = ser.read(bytes_per_test - bytes_read)
                if not chunk:
                    break
                received += chunk
                bytes_read += len(chunk)
            elapsed_time = time.time() - start_time  # TX + RX time
            if received != test_data:
                errors += 1
            tx_times.append(elapsed_time)

        ser.close()

        # Calculate statistics
        avg_time       = mean(tx_times)
        min_time       = min(tx_times)
        max_time       = max(tx_times)
        std_dev        = stdev(tx_times) if num_tests > 1 else 0

        # Actual baud rate: Adjust for TX-only or TX+RX
        effective_bits = total_bits_per_test * 2
        actual_baud    = effective_bits / avg_time if avg_time > 0 else 0
        success_rate   = ((num_tests - errors) / num_tests) * 100

        # Print results
        print(f"\nUART Test Results for {port}:")
        print(f"Test Parameters:")
        print(f"- Target Baud Rate: {baudrate:,} bps")
        print(f"- Data Size: {bytes_per_test:,} bytes")
        print(f"- Number of Tests: {num_tests}")
        print(f"\nPerformance Metrics:")
        print(f"- Successful Transmissions: {num_tests - errors}/{num_tests} ({success_rate:.1f}%)")
        print(f"- Transmission Times:")
        print(f"  * Minimum: {min_time:.6f} sec")
        print(f"  * Average: {avg_time:.6f} sec")
        print(f"  * Maximum: {max_time:.6f} sec")
        print(f"  * Std Dev: {std_dev:.6f} sec")
        print(f"- Estimated Actual Baud Rate: {actual_baud:,.0f} bps")
        print(f"- Baud Rate Accuracy: {(actual_baud / baudrate) * 100:.1f}% of target")

        if errors > 0:
            print(f"\nWarning: {errors} transmission errors detected")

    except Exception as e:
        print(f"Error on {port}: {e}")

# Main ---------------------------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Multi UART Test.")
    parser.add_argument("--num-uarts",   default=4,    type=int, help="Number of UARTs to tests at the same time.")
    parser.add_argument("--buffer-size", default=1024, type=int, help="Specify Buffer Size for transmissions.")
    parser.add_argument("--num-tests",   default=1000, type=int, help="Number of Iterations.")
    args = parser.parse_args()

    ports   = [f"/dev/ttyLXU{i}" for i in range(args.num_uarts)]
    threads = []

    for port in ports:
        # Create thread.
        t = threading.Thread(
            target=test_uart,
            args=(port,),
            kwargs={"baudrate": 1_000_000, "data_length": args.buffer_size, "num_tests": args.num_tests}
        )

        # Start thread.
        t.start()
        threads.append(t)

    # Wait for threads completion.
    for t in threads:
        t.join()

if __name__ == "__main__":
    main()
