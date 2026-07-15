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
Copy the latest **uart.py** to **path/to/litex/litex/soc/cores/uart.py**

Run the following in the root directory of this repository:
```bash
./acorn.py --build [--load] [--flash] [--variant] [--programmer] [--pcie-variant] [--nb-channel] [--uart-baudrate] [--sys-clk-freq]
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

All UART tests completed.
```
UART0: Setting address 0x03 to channel 0
UART0: Writing byte 0x5a to channel 0
UART0: Writing byte 0x45 to channel 0
UART0: Writing byte 0x13 to channel 0
UART0: Writing byte 0x86 to channel 0
UART0: Writing byte 0x94 to channel 0
UART0: Writing byte 0x53 to channel 0
UART0: Writing byte 0x3e to channel 0
UART0: Writing byte 0xc5 to channel 0
UART0: Writing byte 0xe9 to channel 0
UART0: Writing byte 0x2f to channel 0
UART0: Writing byte 0xef to channel 0
UART0: Setting address 0xd1 to channel 1
UART0: Writing byte 0x5b to channel 1
UART0: Writing byte 0xec to channel 1
UART0: Writing byte 0x03 to channel 1
UART0: Writing byte 0x9e to channel 1
UART0: Writing byte 0xb6 to channel 1
UART0: Writing byte 0x5e to channel 1
UART0: Writing byte 0x17 to channel 1
UART0: Writing byte 0xa3 to channel 1
UART0: Writing byte 0xd9 to channel 1
UART0: Writing byte 0xf8 to channel 1
UART0: Writing byte 0xf2 to channel 1
UART0: Writing byte 0x5d to channel 1
UART0: Setting address 0xb0 to channel 2
UART0: Writing byte 0xe4 to channel 2
UART0: Writing byte 0xd9 to channel 2
UART0: Writing byte 0x04 to channel 2
UART0: Writing byte 0xae to channel 2
UART0: Writing byte 0x28 to channel 2
UART0: Writing byte 0xde to channel 2
UART0: Writing byte 0x09 to channel 2
UART0: Writing byte 0x6d to channel 2
UART0: Setting address 0x68 to channel 3
UART0: Writing byte 0x8f to channel 3
UART0: Writing byte 0x01 to channel 3
UART0: Enabling transmitter
UART0: Read byte 0x5a from channel 0
UART0: Read byte 0x45 from channel 0
UART0: Read byte 0x13 from channel 0
UART0: Read byte 0x86 from channel 0
UART0: Read byte 0x94 from channel 0
UART0: Read byte 0x53 from channel 0
UART0: Read byte 0x3e from channel 0
UART0: Read byte 0xc5 from channel 0
UART0: Read byte 0xe9 from channel 0
UART0: Read byte 0x2f from channel 0
UART0: Read byte 0xef from channel 0
UART0: Read byte 0x5b from channel 1
UART0: Read byte 0xec from channel 1
UART0: Read byte 0x03 from channel 1
UART0: Read byte 0x9e from channel 1
UART0: Read byte 0xb6 from channel 1
UART0: Read byte 0x5e from channel 1
UART0: Read byte 0x17 from channel 1
UART0: Read byte 0xa3 from channel 1
UART0: Read byte 0xd9 from channel 1
UART0: Read byte 0xf8 from channel 1
UART0: Read byte 0xf2 from channel 1
UART0: Read byte 0x5d from channel 1
UART0: Read byte 0xe4 from channel 2
UART0: Read byte 0xd9 from channel 2
UART0: Read byte 0x04 from channel 2
UART0: Read byte 0xae from channel 2
UART0: Read byte 0x28 from channel 2
UART0: Read byte 0xde from channel 2
UART0: Read byte 0x09 from channel 2
UART0: Read byte 0x6d from channel 2
UART0: Read byte 0x8f from channel 3
UART0: Read byte 0x01 from channel 3
UART0: Test completed with 0 errors
UART0: Disabling loopback mode
UART0: Test thread completed
Thread for UART0 completed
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
   litex_cli --write uart_loopback 1
   ```
## [> UARTWrapper details / Use

### [> Gateware

For this demonstration, the `acorn.py` target uses `UARTWrapper` with the following code:

```python
# UARTs ------------------------------------------------------------------------------------
    uart = UARTWrapper(sys_clk_freq,
        pads          = platform.request("uart", 0),
        baudrate      = uart_baudrate,
        tx_pkt_fifo_depth = 16,
        rx_pkt_fifo_depth = 16,
        num_channels = nb_channel,
        phy_cd = "sys",
        rto_init = 8,
        rto = 2,
    )
    self.add_module(name=f"uart", module=uart)
```

`UARTWrapper` module is located in `gateware/uart_wrapper.py`

- `nb_channel` is fixed by the user with `--nb-uart` and is used to defines the number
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

### [> Maximum baudrate experiment for UARTPack
| System Clock | Max Baudrate         | Note    |
|--------------|----------------------|---------|
| 125 MHz      | 31.25 MHz            |         |
| 200 MHz      | 50 MHz               |         |
| 250 MHz      | 62.5 MHz             |         |