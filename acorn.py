#!/usr/bin/env python3

#
# This file is part of LiteX-Boards.
#
# Copyright (c) 2021-2024 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import argparse
import subprocess

from migen import *

from litex.gen import *

from litex.build.generic_platform import Subsignal, Pins
from litex.build.io import DifferentialInput
from litex.build.openocd import OpenOCD

from litex_boards.platforms import sqrl_acorn

from litex.soc.interconnect.csr import *
from litex.soc.integration.soc_core import *
from litex.soc.integration.builder import *

from litex.soc.cores.clock import *
from litex.soc.cores.led   import LedChaser

from litex.build.generic_platform import IOStandard, Misc, Subsignal, Pins

from litepcie.phy.s7pciephy import S7PCIEPHY
from litepcie.software import generate_litepcie_software_headers

from liteeth.phy.a7_gtp import QPLLSettings, QPLL

from gateware.uart_wrapper import UARTWrapper

# IOs ----------------------------------------------------------------------------------------------

_uart_ios = [
    ("uart", 0,
        Subsignal("tx", Pins("AB8")), # J1.3  DIO3_N
        Subsignal("rx", Pins("AA8")), # J1.4  DIO3_P
        Misc("SLEW=FAST"),
        IOStandard("LVCMOS33"),
    ),
    ("uart", 1,
        Subsignal("tx", Pins("Y9")),  # J1.6  DIO1_N
        Subsignal("rx", Pins("W9")),  # J1.7  DIO1_P
        Misc("SLEW=FAST"),
        IOStandard("LVCMOS33"),
    ),
    ("uart", 2,
        Subsignal("tx", Pins("Y8")),  # J1.9  DIO2_P
        Subsignal("rx", Pins("Y7")),  # J1.10 DIO2_N
        Misc("SLEW=FAST"),
        IOStandard("LVCMOS33"),
    ),
    ("uart", 3,
        Subsignal("tx", Pins("V9")),  # J1.9  DIO4_P
        Subsignal("rx", Pins("V8")),  # J1.10 DIO4_N
        Misc("SLEW=FAST"),
        IOStandard("LVCMOS33"),
    ),
]

# CRG ----------------------------------------------------------------------------------------------

class CRG(LiteXModule):
    def __init__(self, platform, sys_clk_freq, with_dram=False):
        self.rst          = Signal()
        self.cd_sys       = ClockDomain()
        self.cd_sys4x     = ClockDomain()
        self.cd_sys4x_dqs = ClockDomain()
        self.cd_idelay    = ClockDomain()

        # Clk/Rst.
        clk200    = platform.request("clk200")
        clk200_se = Signal()
        self.specials += DifferentialInput(clk200.p, clk200.n, clk200_se)

        # PLL.
        self.pll = pll = S7PLL()
        self.comb += pll.reset.eq(self.rst)
        pll.register_clkin(clk200_se, 200e6)
        pll.create_clkout(self.cd_sys,       sys_clk_freq)
        if with_dram:
            pll.create_clkout(self.cd_sys4x,     4*sys_clk_freq)
            pll.create_clkout(self.cd_sys4x_dqs, 4*sys_clk_freq, phase=90)
        platform.add_false_path_constraints(self.cd_sys.clk, pll.clkin) # Ignore sys_clk to pll.clkin path created by SoC's rst.

        # IDelayCtrl.
        if with_dram:
            self.specials += Instance("BUFG", i_I=clk200_se, o_O=self.cd_idelay.clk)
            self.idelayctrl = S7IDELAYCTRL(self.cd_idelay)

# BaseSoC -----------------------------------------------------------------------------------------

class BaseSoC(SoCMini):
    def __init__(self, variant="cle-215+", sys_clk_freq=125e6,
        with_pcie       = False,
        pcie_variant    = "baseboard",
        with_led_chaser = False,
        nb_channel = 4,
        uart_baudrate   = 1000000,
        **kwargs):
        platform      = sqrl_acorn.Platform(variant=variant)
        platform.name = "acorn" # Keep target name

        if pcie_variant == "baseboard":
            platform.add_extension(sqrl_acorn._litex_acorn_baseboard_mini_io, prepend=True)

        # UART Extension on J1.
        platform.add_extension(_uart_ios)

        # SoCCore ----------------------------------------------------------------------------------
        SoCMini.__init__(self, platform, sys_clk_freq,
            ident         = "LiteX SoC on Acorn CLE-101/215(+)",
            ident_version = True,
            with_jtagbone = True,
        )

        # CRG --------------------------------------------------------------------------------------
        self.crg = CRG(platform, sys_clk_freq, with_dram = not self.integrated_main_ram_size)

        # PCIe -------------------------------------------------------------------------------------
        if with_pcie:
            pcie_lanes = {True: 1, False: 4}[pcie_variant == "baseboard"]

            self.pcie_phy = S7PCIEPHY(platform, platform.request(f"pcie_x{pcie_lanes}"),
                data_width = {1: 64, 4: 128}[pcie_lanes],
                bar0_size  = 0x20000)
            self.add_pcie(phy=self.pcie_phy, ndmas=1)

            if variant == "baseboard":
                platform.toolchain.pre_placement_commands.append("reset_property LOC [get_cells -hierarchical -filter {{NAME=~pcie_s7/*gtp_channel.gtpe2_channel_i}}]")
                platform.toolchain.pre_placement_commands.append("set_property LOC GTPE2_CHANNEL_X0Y7 [get_cells -hierarchical -filter {{NAME=~pcie_s7/*gtp_channel.gtpe2_channel_i}}]")

            # PCIe QPLL Settings.
            qpll_pcie_settings = QPLLSettings(
                refclksel  = 0b001,
                fbdiv      = 5,
                fbdiv_45   = 5,
                refclk_div = 1,
            )

            platform.add_platform_command("set_property SEVERITY {{Warning}} [get_drc_checks REQP-49]")

            # Shared QPLL.
            self.qpll = qpll = QPLL(
                gtrefclk0     = self.pcie_phy.pcie_refclk,
                qpllsettings0 = qpll_pcie_settings,
                gtgrefclk1    = Open(),
                qpllsettings1 = None,
            )
            self.pcie_phy.use_external_qpll(qpll_channel=qpll.channels[0])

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

        # Store Number Of UARTs present.
        self.add_constant("NB_CHANNEL", nb_channel)

        # Leds -------------------------------------------------------------------------------------
        if with_led_chaser:
            self.leds = LedChaser(
                pads         = platform.request_all("user_led"),
                sys_clk_freq = sys_clk_freq)

# Build --------------------------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="LiteX SoC on Acorn CLE-101/215(+).")

    # Build/Load/Utilities.
    parser.add_argument("--build",      action="store_true",      help="Build bitstream")
    parser.add_argument("--load",       action="store_true",      help="Load bitstream")
    parser.add_argument("--flash",      action="store_true",      help="Flash bitstream.")
    parser.add_argument("--variant",    default="cle-215+",       help="Board variant (cle-215+, cle-215 or cle-101).")
    parser.add_argument("--driver",     action="store_true",      help="Generate PCIe driver from LitePCIe.")
    parser.add_argument("--programmer", default="openfpgaloader", help="Programmer select from OpenOCD/openFPGALoader.",
        choices=[
            "openocd",
            "openfpgaloader"
    ])

    # System clock frequency.
    parser.add_argument("--sys-clk-freq", default=125e6, type=float, help="System clock frequency.")

    # PCIe parameters.
    parser.add_argument("--pcie-variant", default="baseboard", help="Design variant.", choices=["m2", "baseboard"])

    # SoC parameters.
    parser.add_argument("--nb-channel",    default=4,   type=int, help="Number Of UARTs in gateware.")
    parser.add_argument("--uart-baudrate", default=10e6, type=int, help="UART baudrate.")

    args = parser.parse_args()

    soc = BaseSoC(
        variant       = args.variant,
        sys_clk_freq  = args.sys_clk_freq,
        with_pcie     = True,
        pcie_variant  = args.pcie_variant,
        nb_channel    = args.nb_channel,
        uart_baudrate = args.uart_baudrate,
    )

    builder = Builder(soc, csr_csv="csr.csv", bios_console="lite")
    builder.build(run=args.build)

    # Generate LitePCIe Driver.
    generate_litepcie_software_headers(soc, "software/kernel")

    if args.load:
        prog = soc.platform.create_programmer(args.programmer)
        prog.load_bitstream(builder.get_bitstream_filename(mode="sram"))

    if args.flash:
        prog = soc.platform.create_programmer(args.programmer)
        prog.flash(0, builder.get_bitstream_filename(mode="flash"))

if __name__ == "__main__":
    main()
