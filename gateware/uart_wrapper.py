#
# This file is part of LitePCIe_acorn_UARTs.
#
# Copyright (c) 2025 Enjoy-Digital <enjoy-digital.fr>
#
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litex.soc.interconnect.csr import *

from litex.soc.cores.uart import UARTPads, UARTPHY, UARTPacket

# UARTWrapper --------------------------------------------------------------------------------------

class UARTWrapper(LiteXModule):
    def __init__(self, sys_clk_freq, pads=None,
        baudrate      = 115200,
        tx_pkt_fifo_depth = 128,
        rx_pkt_fifo_depth = 128,
        num_channels = 2,
        phy_cd = "sys",
        rto_init = 8,
        rto = 2,
        ):

        self._loopback = CSRStorage(description="UART Loopback Mode.", fields=[
            CSRField("mode", size=1, values=[
                ("``0b0``", "Normal operation."),
                ("``0b1``", "Loopback operation (TX to RX.")
            ])
        ])

        # # #

        # Local Pads (Nominal/Loopback Mode).
        uart_pads = UARTPads()

        # UART PHY.
        self.uart_phy  = UARTPHY(uart_pads, clk_freq=sys_clk_freq, baudrate=baudrate)

        # UART Core.
        self.uart_core = UARTPacket(self.uart_phy,
            tx_pkt_fifo_depth = tx_pkt_fifo_depth,
            rx_pkt_fifo_depth = rx_pkt_fifo_depth,
            num_channels = num_channels,
            phy_cd = phy_cd,
            rto_init = rto_init,
            rto = rto,
            clk_freq = sys_clk_freq,
            baudrate = baudrate
        )

        # UART Nomimal/Loppback Logic.
        self.comb += [
            # Loopback Mode: UART PHY Tx is directly connected to UART PHY Rx.
            If(self._loopback.fields.mode,
                uart_pads.rx.eq(uart_pads.tx)
            ).Else(
                # Nominal Mode: Physical pads are connected to UART PHY Pads.
                uart_pads.rx.eq(pads.rx),
                pads.tx.eq(uart_pads.tx)
            )
        ]
