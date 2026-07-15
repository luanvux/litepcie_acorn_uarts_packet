## Project Introduction
------------------------

This project demonstrates the integration and usage of multiple LiteX UARTs and their
control via PCIe, either with a dedicated driver or through MMAP.

It is designed for the
[LiteX-Acorn-Baseboard Mini](https://github.com/enjoy-digital/litex-acorn-baseboard),
equipped with:
- An SQRL *Acorn* *CLE-215*, *CLE-215+*, or *CLE-101*
- An *RHSResearchLLC* *NiteFury-II* or *LiteFury*

`acorn.py` is the Target Example and each UART:
- is connected to `J1` IOs (see figure below)
- may be configured to perform loopback

![j1 pinout](https://github.com/user-attachments/assets/4087198e-bcfd-4174-920b-1c0a2bfad893)
## [> Prepare Environment
-------------------------

### [> LiteX

Execute the following commands in a directory of your choice:
- `wget https://raw.githubusercontent.com/enjoy-digital/litex/master/litex_setup.py`
- `chmod +x litex_setup.py`
- `./litex_setup.py --init`
- `sudo ./litex_setup.py --install`
- `sudo ./litex_setup.py --gcc`

**LiteX** requires knowledge of the *Vivado* installation path, which is provided through an environment variable:
```bash
export LITEX_ENV_VIVADO=/opt/Xilinx/Vivado/2021.2
```
This path assumes Vivado 2021.2 is installed in the */opt* directory. Adjust it as needed.

### [> Cloning the Repository

Execute the following:
- `git clone https://github.com/enjoy-digital/litepcie_acorn_uarts`
- Then follow the build instructions in the `README.md` file.

## [> Gateware (LiteX + Vivado)
----------------------------

*Note*: **LiteX** and **Vivado** must be installed on the host computer.

### Build

Run the following in the root directory of this repository:
```bash
./acorn.py --build [--load] [--flash] [--variant] [--programmer] [--pcie-variant] [--nb-uart] [--uart-baudrate]
```

Options:
- `--load`: Loads the bitstream into SRAM (lost after power cycle).
- `--flash`: Writes the bitstream to SPI Flash (persistent).
- `--variant`: Specifies the Acorn variant:
  - `cle-215+` (*xc7a200t-fbg484-3*) (default)
  - `cle-215` (*xc7a200t-fbg484-2*) Equivalent to *RHSResearchLLC NiteFury-II*
  - `cle-101` (*xc7a100t-fgg484-2*) Equivalent to *RHSResearchLLC LiteFury*
- `--programmer` select between `OpenOCD` and `OpenFPGALoader` to load/write bitstream (default: `OpenFPGALoader`)
- `--pcie-variant`: select if the bitstream is targeted to be use with a *baseboard* or using a *M2* adapter (default: `baseboard`)
- `--nb-uart`: Number of integrated UARTs (default: 4, max: 4).
- `--uart-baudrate`: Sets the baud rate (default: 1e6).

## [> Software

The `software/` directory contains:
- `kernel/`: The LitePCIe driver and LiteUART driver.
- `user/`: Applications and tests for validation.

### Kernel

To build and initialize the kernel modules:
```bash
cd software/kernel
make clean all
sudo bash ./init.sh
```

### User Applications

To compile user applications:
```bash
cd software/user
make clean all
```

## [> Tests
-----------

### [> Presence Detection & Access

#### Check if the board is detected and correctly programmed:
```bash
./litepcie_util info
```
Example output:
```
[> FPGA/SoC Info:
-----------------
SoC Identifier   : LiteX SoC on Acorn CLE-101/215(+) 2025-03-03 11:59:49.
```

#### Verify communication:
```bash
./litepcie_util scratch_test
```
Example output:
```bash
[> Scratch register test:
-------------------------
Write 0x12345678 to Scratch register:
Read: 0x12345678
Write 0xdeadbeef to Scratch register:
Read: 0xdeadbeef
```

### [> UART Tests

#### C Code with MMAP Access

The `software/user/` directory contains the `litepcie_uarts_test` application:
```bash
./litepcie_uarts_test
```
Example output:
```
UART2: Test completed with 0 errors out of 2560 words
UART1: Test completed with 0 errors out of 2560 words
UART3: Test completed with 0 errors out of 2560 words
UART0: Test completed with 0 errors out of 2560 words
All UART tests completed.
```

#### Python Code with LiteUART Driver

Unlike the C application, loopback mode must be enabled manually using
`litex_server` and `litex_cli`:

1. In the first terminal:
   ```
   lspci | grep Xilinx  # Obtain PCIe address (XX:YY.Z in first column)
   litex_server --pcie --pcie-bar XX:YY.Z
   ```

2. In a second terminal (execute from the repository root directory):
   ```bash
   litex_cli --write uart0_loopback 1
   litex_cli --write uart1_loopback 1
   litex_cli --write uart2_loopback 1
   litex_cli --write uart3_loopback 1
   ```

Run the test in the `software/user/` directory:
```bash
./test_uarts.py [--num-uarts NUM_UARTS] [--buffer-size BUFFER_SIZE] [--num-tests NUM_TESTS]
```
With:
- `--num-uarts`: number of UARTs to test in parallel.
- `--buffer-size`: length of the buffer to write/read.
- `--num-tests`: number of read/write sequences.

Example output:
```
/dev/ttyLXU0: 100/100 successful transmissions, Longest time: 0.017417 sec
/dev/ttyLXU1: 100/100 successful transmissions, Longest time: 0.017375 sec
/dev/ttyLXU2: 100/100 successful transmissions, Longest time: 0.017586 sec
/dev/ttyLXU3: 100/100 successful transmissions, Longest time: 0.017492 sec
```

#### Python script to evaluate real baudrate
```bash
./test_uart_speed.py [--dev DEV] [--buffer-size BUFFER_SIZE] [--num-tests NUM_TESTS]
```
With:
- `--dev`: the pseudo-device to uses (*/dev/ttyLXUx*)
- `--buffer-size`: length of the buffer to write/read.
- `--num-tests`: number of read/write sequences.

Example output:
```bash
2025-03-04 11:03:29,897 - INFO - Opening serial port /dev/ttyLXU0 at 1000000 baud
2025-03-04 11:03:29,897 - DEBUG - Performing warm-up transmission
2025-03-04 11:03:30,008 - DEBUG - Writer thread started, transferring 512 bytes
2025-03-04 11:03:30,008 - DEBUG - Reader thread started, expecting 512 bytes
2025-03-04 11:03:30,008 - INFO - Starting test with 1000 iterations
2025-03-04 11:03:40,762 - INFO - Test completed, threads joined, port closed

UART Test Results for /dev/ttyLXU0:
Target Baud Rate: 1,000,000 bps
Test Data Size: 512 bytes (random data)
Total Tests: 1000

Performance Statistics:
Success Rate: 1000/1000 (100.0%)
Average Transmission Time: 0.005240 sec
Estimated Actual Baud Rate: 977,174 bps
Baud Rate Accuracy: 97.7%
Time Standard Deviation: 0.003272 sec
```

## [> UARTWrapper details / Use

### [> Gateware

For this demonstration, the `acorn.py` target uses `UARTWrapper` with the following code:

```bash
for i in range(nb_uart):
      uart = UARTWrapper(sys_clk_freq,
          pads          = platform.request("uart", i),
          baudrate      = uart_baudrate,
          tx_fifo_depth = 1024,
          rx_fifo_depth = 1024,
      )
      setattr(self, f"uart{i}", uart)
  # Store Number Of UARTs present.
  self.add_constant("NB_UART", nb_uart)
```

`UARTWrapper` module is located in `gateware/uart_wrapper.py`

- `nb_uart` is fixed by the user with `--nb-uart` and is used to defines the number
  of instances to add.
- IOs associated to `pads` are defined in the top of the file and correspond to a classic
  UART interface with `tx` and `rx` signals
- `uart_baudrate` is fixed by the user with `--uart-baudrate`

This Module allows internal loopback operations.
The mode is configurable at runtime using MMAP with the following code:
```C
litepcie_writel(fd, CSR_UARTX_LOOPBACK_ADDR, enable);
```
with:
- `X` between 0 and 3
- `enable`: 0 for normal Mode, 1 for Loopback Mode.

It also possible to set Mode with `litex_server` and `litex_cli`, as mentioned previouly.

### [> Software

The *software/user/litepcie_uarts_test.c* provides an example of LiteUART usage without a driver.

this code is based on liblitepcie (*software/user/liblitepcie*) and the following functions:
- `uint32_t litepcie_readl(int fd, uint32_t addr);`
- `void litepcie_writel(int fd, uint32_t addr, uint32_t val);`

Where:
- `fd` is a file descriptor
- `addr` is the absolute address of a register (see *software/kernel/csr.h*)

#### Writing a character

The following code checks if the UART TX FIFO is not full (`OFF_TXFULL` register
and writes a byte into the `OFF_RXTX` register.

`uart->uart_base_addr` is the absolute address of a specific instance and `OFF_xxx`
are relative addresses.

```C
static void uart_test_putchar(int fd, uart_test_t *uart, uint8_t c)
{
    while (litepcie_readl(fd, uart->uart_base_addr + OFF_TXFULL))
        usleep(1);

    /* write caracter to FIFO */
    litepcie_writel(fd, uart->uart_base_addr + OFF_RXTX, c);
}
```

#### Reading a character

This function wait until FIFO is not empty (indicating
the reception of at least one byte), and reads characters by accessing `RXTX` register

```C
/* Function to Read a Byte */
static uint8_t uart_test_getchar(int fd, uart_test_t *uart)
{
    uint32_t timeout = 0;
    /* wait until read FIFO is not empty */
    while (litepcie_readl(fd, uart->uart_base_addr + OFF_RXEMPTY)) {
        usleep(1);
        timeout++;
        if (timeout == 1000)
            break;
    }

    /* read a caracter to FIFO */
    return (uint8_t)litepcie_readl(fd, uart->uart_base_addr + OFF_RXTX);
}
```