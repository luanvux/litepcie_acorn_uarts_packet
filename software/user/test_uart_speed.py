#!/usr/bin/env python3
#
# This file is part of LitePCIe-Acorn-UARTs.
#
# Copyright (c) 2025 Enjoy-Digital <enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import argparse
import logging
import os
import queue
import serial
import threading
import time
from statistics import mean, stdev

# Configure logging
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')

# UARTSpeedTester ----------------------------------------------------------------------------------

class UARTSpeedTester:
    def __init__(self, port, buffer_size=1024, baudrate=1000000, num_tests=100):
        # UART Configuration.
        self.port          = port
        self.baudrate      = baudrate

        # Buffer size and values.
        self.buffer_size   = buffer_size
        self.test_data     = os.urandom(self.buffer_size)

        # Test Length (number of buffer to sent/receive).
        self.num_tests     = num_tests

        # statistics.
        self.results_queue = queue.Queue()
        self.stop_event    = threading.Event()

    def writer_thread(self, ser):
        """ Thread for writing data to serial port """
        bytes_transferred = len(self.test_data)
        logging.debug(f"Writer thread started, transferring {bytes_transferred} bytes")
        for i in range(self.num_tests):
            if self.stop_event.is_set():
                #logging.debug("Writer thread stopping due to stop event")
                break
            try:
                start_time = time.time()
                ser.write(self.test_data)
                self.results_queue.put(('write', start_time, bytes_transferred))
                #logging.debug(f"Test {i+1}: Wrote {bytes_transferred} bytes at {start_time}")
                time.sleep(0.01)
            except Exception as e:
                logging.error(f"Writer thread error: {e}")
                self.stop_event.set()
                break

    def reader_thread(self, ser):
        """ Thread for reading data from serial port. """
        bytes_transferred = len(self.test_data)
        logging.debug(f"Reader thread started, expecting {bytes_transferred} bytes")
        while not self.stop_event.is_set():
            #print(f"a {ser.in_waiting} {bytes_transferred}")
            try:
                if ser.in_waiting >= self.buffer_size:
                    end_time = time.time()
                    received = ser.read(bytes_transferred)
                    self.results_queue.put(('read', end_time, received))
                    #logging.debug(f"Read {len(received)} bytes at {end_time}")
            except Exception as e:
                logging.error(f"Reader thread error: {e}")
                self.stop_event.set()
                break

    def run_test(self):
        """ Main method to starts threads, collects results and print statistics """
        try:
            # Initialize serial connection
            logging.info(f"Opening serial port {self.port} at {self.baudrate} baud")
            ser = serial.Serial(self.port, self.baudrate, timeout=0.1)

            # Clear buffers and warm up
            ser.reset_input_buffer()
            ser.reset_output_buffer()
            logging.debug("Performing warm-up transmission")
            ser.write(self.test_data)
            while True:
                t = ser.read(len(self.test_data))
                if len(t) == 0:
                    break

            # Start threads
            writer = threading.Thread(target=self.writer_thread, args=(ser,))
            reader = threading.Thread(target=self.reader_thread, args=(ser,))
            writer.start()
            reader.start()

            # Collect results
            write_times              = []
            read_times               = []
            successful_transmissions = 0
            timings                  = {}

            logging.info(f"Starting test with {self.num_tests} iterations")
            while (len(write_times) < self.num_tests or len(read_times) < self.num_tests) and not self.stop_event.is_set():
                try:
                    event_type, timestamp, data = self.results_queue.get(timeout=1.0)
                    if event_type == 'write':
                        write_times.append(timestamp)
                        timings[timestamp] = {'start': timestamp}
                        #logging.debug(f"Processed write event at {timestamp}")
                    elif event_type == 'read':
                        read_times.append(timestamp)
                        closest_write = min(timings.keys(), key=lambda x: abs(x - timestamp))
                        if timestamp > closest_write:
                            timings[closest_write]['end'] = timestamp
                            if data == self.test_data:
                                successful_transmissions += 1
                            else:
                                logging.warning("Data mismatch detected")
                        #logging.debug(f"Processed read event at {timestamp}")
                except queue.Empty:
                    logging.debug("Queue timeout, no more data")
                    break
                except Exception as e:
                    logging.error(f"Result processing error: {e}")
                    break

            # Cleanup
            self.stop_event.set()
            writer.join()
            reader.join()
            ser.close()
            logging.info("Test completed, threads joined, port closed")

            # Analyze results
            transmission_times = [t['end'] - t['start'] for t in timings.values() if 'end' in t]
            if not transmission_times:
                logging.error("No complete transmissions recorded")
                return

            bytes_transferred = len(self.test_data)
            bits_transferred = bytes_transferred * 10

            # Calculate statistics
            avg_time = mean(transmission_times)
            actual_baud = bits_transferred / avg_time if avg_time > 0 else 0
            success_rate = (successful_transmissions / self.num_tests) * 100

            # Print results
            print(f"\nUART Test Results for {self.port}:")
            print(f"Target Baud Rate: {self.baudrate:,} bps")
            print(f"Test Data Size: {bytes_transferred} bytes (random data)")
            print(f"Total Tests: {self.num_tests}")
            print(f"\nPerformance Statistics:")
            print(f"Success Rate: {successful_transmissions}/{self.num_tests} ({success_rate:.1f}%)")
            print(f"Average Transmission Time: {avg_time:.6f} sec")
            print(f"Estimated Actual Baud Rate: {actual_baud:,.0f} bps")
            print(f"Baud Rate Accuracy: {(actual_baud/self.baudrate)*100:.1f}%")
            if transmission_times:
                print(f"Time Standard Deviation: {stdev(transmission_times):.6f} sec")
            if successful_transmissions < self.num_tests:
                print(f"Errors: {self.num_tests - successful_transmissions} transmissions failed")

        except Exception as e:
            logging.error(f"Main test error: {e}")
            self.stop_event.set()

# Main ---------------------------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="UART Baudrate Test.")
    parser.add_argument("--dev",         default="/dev/ttyLXU0", help="/dev device to uses.")
    parser.add_argument("--buffer-size", default=512,  type=int, help="Specify Buffer Size for transmissions.")
    parser.add_argument("--num-tests",   default=1000, type=int, help="Number of Iterations.")
    args = parser.parse_args()

    try:
        tester = UARTSpeedTester(args.dev, buffer_size=args.buffer_size, num_tests=args.num_tests)
        tester.run_test()
    except Exception as e:
        print(f"Test execution failed: {e}")
if __name__ == "__main__":
    main()
