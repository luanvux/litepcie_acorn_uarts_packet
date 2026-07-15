#
# This file is part of LiteX.
#
# Copyright (c) 2014 Yann Sionneau <ys@m-labs.hk>
# Copyright (c) 2015-2020 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2015 Sebastien Bourdeauducq <sb@m-labs.hk>
# Copyright (c) 2018 Tim 'mithro' Ansell <me@mith.ro>
# SPDX-License-Identifier: BSD-2-Clause

from math import log2

from migen import *
from migen.genlib.record import Record
from migen.genlib.cdc import MultiReg

from litex.gen import *
from litex.gen.genlib.misc import WaitTimer

from litex.soc.interconnect.csr import *
from litex.soc.interconnect.csr_eventmanager import *
from litex.soc.interconnect import wishbone
from litex.soc.interconnect import stream

# Common -------------------------------------------------------------------------------------------

def UARTPads():
    return Record([("tx", 1), ("rx", 1)])

class UARTInterface:
    def __init__(self):
        self.sink   = stream.Endpoint([("data", 8)])
        self.source = stream.Endpoint([("data", 8)])

# RS232 PHY ----------------------------------------------------------------------------------------

RS232_IDLE  = 1
RS232_START = 0
RS232_STOP  = 1

class RS232PHYInterface(UARTInterface): pass


class RS232ClkPhaseAccum(LiteXModule):
    def __init__(self, tuning_word, mode="tx"):
        assert mode in ["tx", "rx"]
        self.enable = Signal()
        self.tick   = Signal()

        # # #

        phase = Signal(32, reset_less=True)
        self.sync += Cat(phase, self.tick).eq(tuning_word if mode == "tx" else 2**31)
        self.sync += If(self.enable, Cat(phase, self.tick).eq(phase + tuning_word))


class RS232PHYTX(LiteXModule):
    def __init__(self, pads, tuning_word):
        self.sink = sink = stream.Endpoint([("data", 8)])

        # # #

        pads.tx.reset = 1

        data  = Signal(8, reset_less=True)
        count = Signal(4, reset_less=True)

        # Clock Phase Accumulator.
        self.clk_phase_accum = clk_phase_accum = RS232ClkPhaseAccum(tuning_word, mode="tx")

        # FSM
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            # Reset Count and set TX to Idle.
            NextValue(count,   0),
            NextValue(pads.tx, RS232_IDLE),
            # Wait for TX data to transmit.
            If(sink.valid,
                NextValue(pads.tx, RS232_START),
                NextValue(data, sink.data),
                NextState("RUN")
            )
        )
        fsm.act("RUN",
            # Enable Clock Phase Accumulator.
            clk_phase_accum.enable.eq(1),
            # On Clock Phase Accumulator tick:
            If(clk_phase_accum.tick,
                # Set TX data.
                NextValue(pads.tx, data),
                # Increment Count.
                NextValue(count, count + 1),
                # Shift TX data.
                NextValue(data, Cat(data[1:], RS232_STOP)),
                # When 10-bit have been transmitted...
                If(count == (10 - 1),
                    # Ack sink and return to Idle.
                    sink.ready.eq(1),
                    NextState("IDLE")
                )
            )
        )


class RS232PHYRX(LiteXModule):
    def __init__(self, pads, tuning_word):
        self.source = source = stream.Endpoint([("data", 8)])

        # # #

        data  = Signal(8, reset_less=True)
        count = Signal(4, reset_less=True)

        # Clock Phase Accumulator.
        self.clk_phase_accum = clk_phase_accum = RS232ClkPhaseAccum(tuning_word, mode="rx")

        # Resynchronize pads.rx and generate delayed version.
        rx   = Signal()
        rx_d = Signal()
        self.specials += MultiReg(pads.rx, rx)
        self.sync += rx_d.eq(rx)

        # FSM
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            # Reset Count.
            NextValue(count, 0),
            # Wait for RX Start bit.
            If((rx == RS232_START) & (rx_d == RS232_IDLE),
                NextState("RUN")
            )
        )
        fsm.act("RUN",
            # Enable Clock Phase Accumulator.
            clk_phase_accum.enable.eq(1),
            # On Clock Phase Accumulator tick:
            If(clk_phase_accum.tick,
                # Increment Count.
                NextValue(count, count + 1),
                # Shift RX data.
                NextValue(data, Cat(data[1:], rx)),
                # When 10-bit have been received...
                If(count == (10 - 1),
                    # Produce data (but only when RX Stop bit is seen).
                    source.valid.eq(rx == RS232_STOP),
                    source.data.eq(data),
                    NextState("IDLE")
                )
            )
        )


class RS232PHY(LiteXModule):
    def __init__(self, pads, clk_freq, baudrate=115200, with_dynamic_baudrate=False):
        tuning_word = int((baudrate/clk_freq)*2**32)
        if with_dynamic_baudrate:
            self._tuning_word  = CSRStorage(32, reset=tuning_word)
            tuning_word = self._tuning_word.storage
        self.tx = RS232PHYTX(pads, tuning_word)
        self.rx = RS232PHYRX(pads, tuning_word)
        self.sink, self.source = self.tx.sink, self.rx.source


class RS232PHYMultiplexer(LiteXModule):
    def __init__(self, phys, phy):
        self.sel = Signal(max=len(phys))

        # # #

        cases = {}
        for n in range(len(phys)):
            # don't stall uarts when not selected
            self.comb += phys[n].sink.ready.eq(1)
            # connect core to phy
            cases[n] = [
                phy.source.connect(phys[n].source),
                phys[n].sink.connect(phy.sink)
            ]
        self.comb += Case(self.sel, cases)


class RS232PHYModel(LiteXModule):
    def __init__(self, pads):
        self.sink   = stream.Endpoint([("data", 8)])
        self.source = stream.Endpoint([("data", 8)])

        self.comb += [
            pads.source_valid.eq(self.sink.valid),
            pads.source_data.eq(self.sink.data),
            self.sink.ready.eq(pads.source_ready),

            self.source.valid.eq(pads.sink_valid),
            self.source.data.eq(pads.sink_data),
            pads.sink_ready.eq(self.source.ready)
        ]

# UART ---------------------------------------------------------------------------------------------

def _get_uart_fifo(depth, sink_cd="sys", source_cd="sys"):
    if sink_cd != source_cd:
        fifo = stream.AsyncFIFO([("data", 8)], depth)
        return ClockDomainsRenamer({"write": sink_cd, "read": source_cd})(fifo)
    else:
        return stream.SyncFIFO([("data", 8)], depth, buffered=True)

def UARTPHY(pads, clk_freq, baudrate, with_dynamic_baudrate=False):
    # FT245 Asynchronous FIFO mode (baudrate ignored)
    if hasattr(pads, "rd_n") and hasattr(pads, "wr_n"):
        from litex.soc.cores.usb_fifo import FT245PHYAsynchronous
        return FT245PHYAsynchronous(pads, clk_freq)
    # RS232
    else:
        return  RS232PHY(pads, clk_freq, baudrate, with_dynamic_baudrate=with_dynamic_baudrate)

class UART(LiteXModule, UARTInterface):
    def __init__(self, phy=None,
            tx_fifo_depth = 16,
            rx_fifo_depth = 16,
            rx_fifo_rx_we = False,
            phy_cd        = "sys"):
        self._rxtx    = CSR(8) # RX/TX Data.
        self._txfull  = CSRStatus(description="TX FIFO Full.")
        self._rxempty = CSRStatus(description="RX FIFO Empty.")

        self.ev    = EventManager()
        self.ev.tx = EventSourceProcess(edge="rising")
        self.ev.rx = EventSourceProcess(edge="rising")
        self.ev.finalize()

        self._txempty = CSRStatus(description="TX FIFO Empty.")
        self._rxfull  = CSRStatus(description="RX FIFO Full.")

        # # #

        UARTInterface.__init__(self)

        # PHY
        # ---
        if phy is not None:
            self.comb += phy.source.connect(self.sink)
            self.comb += self.source.connect(phy.sink)

        # TX
        # --
        self.tx_fifo = tx_fifo = _get_uart_fifo(tx_fifo_depth, source_cd=phy_cd)
        self.comb += [
            # CSR --> FIFO.
            tx_fifo.sink.valid.eq(self._rxtx.re),
            tx_fifo.sink.data.eq(self._rxtx.r),

            # FIFO --> Source.
            tx_fifo.source.connect(self.source),

            # CSR Status.
            self._txfull.status.eq(~tx_fifo.sink.ready),
            self._txempty.status.eq(~tx_fifo.source.valid),

            # IRQ (When FIFO becomes non-full).
            self.ev.tx.trigger.eq(tx_fifo.sink.ready)
        ]

        # RX
        # --
        self.rx_fifo = rx_fifo = _get_uart_fifo(rx_fifo_depth, sink_cd=phy_cd)
        self.comb += [
            # Sink --> FIFO.
            self.sink.connect(rx_fifo.sink),

            # FIFO --> CSR.
            self._rxtx.w.eq(rx_fifo.source.data),
            rx_fifo.source.ready.eq(self.ev.rx.clear | (rx_fifo_rx_we & self._rxtx.we)),

            # Status.
            self._rxempty.status.eq(~rx_fifo.source.valid),
            self._rxfull.status.eq(~rx_fifo.sink.ready),

            # IRQ (When FIFO becomes non-empty).
            self.ev.rx.trigger.eq(rx_fifo.source.valid)
        ]

    def add_auto_tx_flush(self, sys_clk_freq, timeout=1e-2, interval=2):
        # Add automatic TX flush when ready is not active for a long time (timeout), this can prevent
        # stalling the UART (and thus CPU) when the PHY is not operational at startup.

        flush_ep    = stream.Endpoint([("data", 8)])
        flush_count = Signal(int(log2(interval)))

        # Insert Flush Endpoint between TX FIFO and Source.
        self.comb += self.tx_fifo.source.connect(flush_ep)
        self.comb += flush_ep.connect(self.source)

        # Flush TX FIFO when Source.ready is inactive for timeout (with interval cycles between
        # each ready).
        self.timer = timer = WaitTimer(timeout*sys_clk_freq)
        self.comb += timer.wait.eq(~self.source.ready)
        self.sync += flush_count.eq(flush_count + 1)
        self.comb += If(timer.done, flush_ep.ready.eq(flush_count == 0))
        #self.sync += If(flush_ep.valid & flush_ep.ready, Display("%c", flush_ep.data))

# UART Bone ----------------------------------------------------------------------------------------

CMD_WRITE_BURST_INCR  = 0x01
CMD_READ_BURST_INCR   = 0x02
CMD_WRITE_BURST_FIXED = 0x03
CMD_READ_BURST_FIXED  = 0x04

class Stream2Wishbone(LiteXModule):
    def __init__(self, phy=None, clk_freq=None, data_width=32, address_width=32):
        self.sink     = sink   = stream.Endpoint([("data", 8)]) if phy is None else phy.source
        self.source   = source = stream.Endpoint([("data", 8)]) if phy is None else phy.sink
        self.wishbone = wishbone.Interface(data_width=data_width, address_width=address_width, addressing="word")

        # # #
        assert data_width    in [8, 16, 32]
        assert address_width in [8, 16, 32, 64]

        cmd              = Signal(8,                           reset_less=True)
        incr             = Signal()
        length           = Signal(8,                           reset_less=True)
        address          = Signal(address_width,               reset_less=True)
        data             = Signal(data_width,                  reset_less=True)
        data_bytes_count = Signal(int(log2(data_width//8)),    reset_less=True)
        addr_bytes_count = Signal(int(log2(address_width//8)), reset_less=True)
        words_count      = Signal(8,                           reset_less=True)

        data_bytes_count_done  = (data_bytes_count == (data_width//8 - 1))
        addr_bytes_count_done  = (addr_bytes_count == (address_width//8 - 1))
        words_count_done  = (words_count == (length - 1))

        self.fsm   = fsm   = ResetInserter()(FSM(reset_state="RECEIVE-CMD"))
        self.timer = timer = WaitTimer(100e-3*clk_freq)
        self.comb += timer.wait.eq(~fsm.ongoing("RECEIVE-CMD"))
        self.comb += fsm.reset.eq(timer.done)
        fsm.act("RECEIVE-CMD",
            sink.ready.eq(1),
            NextValue(data_bytes_count, 0),
            NextValue(addr_bytes_count, 0),
            NextValue(words_count, 0),
            If(sink.valid,
                NextValue(cmd, sink.data),
                NextState("RECEIVE-LENGTH")
            )
        )
        fsm.act("RECEIVE-LENGTH",
            sink.ready.eq(1),
            If(sink.valid,
                NextValue(length, sink.data),
                NextState("RECEIVE-ADDRESS")
            )
        )
        fsm.act("RECEIVE-ADDRESS",
            sink.ready.eq(1),
            If(sink.valid,
                NextValue(address, Cat(sink.data, address)),
                NextValue(addr_bytes_count, addr_bytes_count + 1),
                If(addr_bytes_count_done,
                    If((cmd == CMD_WRITE_BURST_INCR) | (cmd == CMD_WRITE_BURST_FIXED),
                        NextValue(incr, cmd == CMD_WRITE_BURST_INCR),
                        NextState("RECEIVE-DATA")
                    ).Elif((cmd == CMD_READ_BURST_INCR) | (cmd == CMD_READ_BURST_FIXED),
                        NextValue(incr, cmd == CMD_READ_BURST_INCR),
                        NextState("READ-DATA")
                    ).Else(
                        NextState("RECEIVE-CMD")
                    )
                )
            )
        )
        fsm.act("RECEIVE-DATA",
            sink.ready.eq(1),
            If(sink.valid,
                NextValue(data, Cat(sink.data, data)),
                NextValue(data_bytes_count, data_bytes_count + 1),
                If(data_bytes_count_done,
                    NextState("WRITE-DATA")
                )
            )
        )
        self.comb += [
            self.wishbone.adr.eq(address),
            self.wishbone.dat_w.eq(data),
            self.wishbone.sel.eq(2**(data_width//8) - 1)
        ]
        fsm.act("WRITE-DATA",
            sink.ready.eq(0),
            self.wishbone.stb.eq(1),
            self.wishbone.we.eq(1),
            self.wishbone.cyc.eq(1),
            If(self.wishbone.ack,
                NextValue(words_count, words_count + 1),
                NextValue(address, address + incr),
                If(words_count_done,
                    NextState("RECEIVE-CMD")
                ).Else(
                    NextState("RECEIVE-DATA")
                )
            )
        )
        fsm.act("READ-DATA",
            sink.ready.eq(0),
            self.wishbone.stb.eq(1),
            self.wishbone.we.eq(0),
            self.wishbone.cyc.eq(1),
            If(self.wishbone.ack,
                NextValue(data, self.wishbone.dat_r),
                NextState("SEND-DATA")
            )
        )
        cases = {}
        for i, n in enumerate(reversed(range(data_width//8))):
            cases[i] = source.data.eq(data[8*n:])
        self.comb += Case(data_bytes_count, cases)
        fsm.act("SEND-DATA",
            sink.ready.eq(0),
            source.valid.eq(1),
            If(source.ready,
                NextValue(data_bytes_count, data_bytes_count + 1),
                If(data_bytes_count_done,
                    NextValue(words_count, words_count + 1),
                    NextValue(address, address + incr),
                    If(words_count_done,
                        NextState("RECEIVE-CMD")
                    ).Else(
                        NextState("READ-DATA")
                    )
                )
            )
        )
        self.comb += source.last.eq(data_bytes_count_done & words_count_done)
        if hasattr(source, "length"):
            self.comb += source.length.eq((data_width//8)*length)


class UARTBone(Stream2Wishbone):
    def __init__(self, phy, clk_freq, cd="sys", address_width=32):
        if cd == "sys":
            self.phy = phy
            Stream2Wishbone.__init__(self, self.phy, clk_freq=clk_freq, address_width=address_width)
        else:
            self.phy = ClockDomainsRenamer(cd)(phy)
            self.tx_cdc = stream.ClockDomainCrossing([("data", 8)], cd_from="sys", cd_to=cd)
            self.rx_cdc = stream.ClockDomainCrossing([("data", 8)], cd_from=cd,    cd_to="sys")
            self.comb += self.phy.source.connect(self.rx_cdc.sink)
            self.comb += self.tx_cdc.source.connect(self.phy.sink)
            Stream2Wishbone.__init__(self, clk_freq=clk_freq, address_width=address_width)
            self.comb += self.rx_cdc.source.connect(self.sink)
            self.comb += self.source.connect(self.tx_cdc.sink)

class UARTWishboneBridge(UARTBone):
    def __init__(self, pads, clk_freq, baudrate=115200, cd="sys"):
        self.phy = RS232PHY(pads, clk_freq, baudrate)
        UARTBone.__init__(self, self.phy, clk_freq, cd)

# UART Multiplexer ---------------------------------------------------------------------------------

class UARTMultiplexer(LiteXModule):
    def __init__(self, uarts, uart):
        self.sel = Signal(max=len(uarts))

        # # #

        cases = {}
        for n in range(len(uarts)):
            cases[n] = [
                uart.tx.eq(uarts[n].tx),
                uarts[n].rx.eq(uart.rx)
            ]
        self.comb += Case(self.sel, cases)

# UART Crossover -----------------------------------------------------------------------------------

class UARTCrossover(UART):
    """
    UART crossover trough Wishbone bridge.

    Creates a fully compatible UART that can be used by the CPU as a regular UART and adds a second
    UART, cross-connected to the main one to allow terminal emulation over a Wishbone bridge.
    """
    def __init__(self, **kwargs):
        assert kwargs.get("phy", None) == None
        UART.__init__(self, **kwargs)
        self.xover = UART(tx_fifo_depth=1, rx_fifo_depth=16, rx_fifo_rx_we=True)
        self.comb += [
            self.source.connect(self.xover.sink),
            self.xover.source.connect(self.sink)
        ]

# CRC Engine -----------------------------------------------------------------------------------

class LiteUartCRCEngine(LiteXModule):
    """
    This module calculates the next CRC value based on the previous CRC value and the current data input.

    Parameters
    ----------
    width : int
        The bit width of the data bus and CRC value.
    polynom : int
        The polynomial used for the CRC calculation, specified as an integer (e.g., 0x04C11DB7 for IEEE 802.3).
    """
    def __init__(self, data_width, width, polynom):
        self.data     = Signal(data_width) # Data (Input).
        self.crc_prev = Signal(width)      # CRC Previous (Input).
        self.crc_next = Signal(width)      # CRC Next (Output).

        # # #

        # Determine bits affected by the polynom.
        polynom_taps = [bit for bit in range(width) if (1 << bit) & polynom]

        # Prepare the list for CRC calculation through LFSR.
        crc_bits = [[("state", i)] for i in range(width)]
        for n in range(data_width):
            feedback = crc_bits.pop(-1) + [("din", n)]
            for pos in range(width - 1):
                if (pos + 1) in polynom_taps:
                    crc_bits[pos] += feedback
                crc_bits[pos] = self.optimize_xors(crc_bits[pos])
            crc_bits.insert(0, feedback)

        # Calculate the next CRC value based on XOR operations.
        for i in range(width):
            xors = []
            for t, n in crc_bits[i]:
                if t == "state":
                    xors += [self.crc_prev[n]]
                elif t == "din":
                    xors += [self.data[n]]
            self.comb += self.crc_next[i].eq(Reduce("XOR", xors))

    @staticmethod
    def optimize_xors(bits):
        """Return items with odd occurrences for XOR optimization."""
        from collections import Counter
        return [bit for bit, count in Counter(bits).items() if count % 2 == 1]

# CRC32 ----------------------------------------------------------------------------------------

@ResetInserter()
@CEInserter()
class LiteUartCRC32(LiteXModule):
    """ CRC32 for UART

    Parameters
    ----------
    data_width : int
        Width of the data bus.

    Attributes
    ----------
    data : in
        Data input.
    be : in
        Data byte enable (optional, defaults to full word).
    value : out
        CRC value (used for generator).
    error : out
        CRC error (used for checker).
    """
    width   = 32
    polynom = 0x04c11db7
    init    = 2**width - 1
    check   = 0xc704dd7b
    def __init__(self, data_width):
        self.data  = Signal(data_width)
        self.be    = Signal(data_width//8, reset=2**data_width//8 - 1)
        self.value = Signal(self.width)
        self.error = Signal()

        # # #

        # Create a CRC Engine for each byte segment.
        # Ex for a 32-bit Data-Path, we create 4 engines: 8, 16, 24 and 32-bit engines.
        engines = []
        for n in range(data_width//8):
            engine = LiteUartCRCEngine(
                data_width = (n + 1)*8,
                width      = self.width,
                polynom    = self.polynom,
            )
            engines.append(engine)
        self.submodules += engines

        # Register Full-Word CRC Engine (last one).
        reg = Signal(self.width, reset=self.init)
        self.sync += reg.eq(engines[-1].crc_next)

        # Select CRC Engine/Result.
        for n in range(data_width//8):
            self.comb += [
                engines[n].data.eq(self.data),
                engines[n].crc_prev.eq(reg),
                If(self.be[n],
                    self.value.eq(engines[n].crc_next[::-1] ^ self.init),
                    self.error.eq(engines[n].crc_next != self.check),
                )
            ]


# UART Packet -----------------------------------------------------------------------------------
class UARTPacket(LiteXModule, UARTInterface):
    """
    UART with automatic packet detection based on RX line idle time.

    - Receives data into RX FIFO
    - When RX line is idle for 1 byte-time, copies current RX FIFO to packet FIFO
    - Clears RX FIFO after copying
    - Waits for next activity on RX line before detecting packets again
    """
    def __init__(self, phy=None,
                tx_pkt_fifo_depth=128,
                rx_pkt_fifo_depth=128,
                num_channels=2,
                phy_cd="sys",
                rto_init=8,
                rto=2,
                clk_freq=None,
                baudrate=None):

        # Basic CSRs - similar to UART class
        # Note that UARTPacket class is used for multiple channels, so the CSRs are different.
        # Keep following register is only for compatibility with previous UART class.
        # No practical use.
        
        self._rxtx    = CSR(8) # RX/TX Data.
        self._txfull  = CSRStatus(description="TX FIFO Full.")
        self._rxempty = CSRStatus(description="RX FIFO Empty.")

        # Event manager - similar to UART class
        self.ev    = EventManager()
        self.ev.tx = EventSourceProcess(edge="rising")
        self.ev.rx = EventSourceProcess(edge="rising")
        self.ev.finalize()

        # More status registers - similar to UART class
        self._txempty = CSRStatus(description="TX FIFO Empty.")
        self._rxfull  = CSRStatus(description="RX FIFO Full.")

        self._txcomp = CSRStatus(description="Complete transfer FIFOn")

        self._rto_init_fail = CSRStatus(description="RTO INITIAL FAIL")

        # Address
        # self._start = CSRStatus(1)
        self._start = CSR(1)

        # # #
        UARTInterface.__init__(self)


        # PHY
        # ---
        if phy is not None:
            self.comb += phy.source.connect(self.sink)
            self.comb += self.source.connect(phy.sink)

        # TX-FIFO
        # --
        self.tx_fifo = tx_fifo = _get_uart_fifo(tx_pkt_fifo_depth+4, source_cd=phy_cd)
        self.comb += [
            # FIFO --> Source.
            tx_fifo.source.connect(self.source)
        ]

        # RX-FIFO
        # --
        self.rx_fifo = rx_fifo = _get_uart_fifo(rx_pkt_fifo_depth+4, sink_cd=phy_cd)
        self.comb += [
            # Sink --> FIFO.
            self.sink.connect(rx_fifo.sink),
        ]

        #--------------------------------------------------------
        # Packet FIFO Logic
        #---------------------------------------------------------
        # Flush RX_FIFO
        flush_rx_pkt_fifo = Signal(int(log2(rx_pkt_fifo_depth)))

        # fifo_count: index of current FIFO being sent
        self.fifo_count = fifo_count = Signal(int(log2(num_channels)))
        self.send_addr_data = send_addr_data = Signal(8)

        # Multi channel logic
        self.tx_pkt_fifos = []
        self.rx_pkt_fifos = []
        self._rxtxs = []
        self._addrs = []
        self._txcounts = []
        self._rxcounts = []
        self._txfulls = []
        self._rxemptys = []
        self._rx_crc_fail_counts = []
        self._rx_rto_fail_counts = []
        self._unknown_addr_counts = []

        for i in range(num_channels):
            print(f"Debug UART: Initializing channel {i}")
            # TX_PKT_FIFO
            tx_pkt_fifo =_get_uart_fifo(tx_pkt_fifo_depth, source_cd=phy_cd)
            setattr(self, f"tx_pkt_fifo{i}", tx_pkt_fifo)
            self.tx_pkt_fifos.append(tx_pkt_fifo)

            # RX_PKT_FIFO
            rx_pkt_fifo =_get_uart_fifo(rx_pkt_fifo_depth, source_cd=phy_cd)
            setattr(self, f"rx_pkt_fifo{i}", rx_pkt_fifo)
            self.rx_pkt_fifos.append(rx_pkt_fifo)

            # _rxtx CSR
            _rxtx = CSR(8, name=f"rxtx{i}")
            setattr(self, f"_rxtx{i}", _rxtx)
            self._rxtxs.append(_rxtx)

            # _txfull CSR
            _txfull = CSRStatus(name=f"txfull{i}")
            setattr(self, f"_txfull{i}", _txfull)
            self._txfulls.append(_txfull)

            # _rxempty CSR
            _rxempty = CSRStatus(name=f"rxempty{i}")
            setattr(self, f"_rxempty{i}", _rxempty)
            self._rxemptys.append(_rxempty)

            # _addr CSR
            _addr  = CSRStorage(8, name=f"addr{i}")
            setattr(self, f"_addr{i}", _addr)
            self._addrs.append(_addr)

            # _txcount CSR
            _txcount = CSRStatus(int(log2(tx_pkt_fifo_depth)), name=f"txcount{i}")
            setattr(self, f"_txcount{i}", _txcount)
            self._txcounts.append(_txcount)

            # _rxcount CSR
            _rxcount = CSRStatus(int(log2(rx_pkt_fifo_depth)), name=f"rxcount{i}")
            setattr(self, f"_rxcount{i}", _rxcount)
            self._rxcounts.append(_rxcount)

            # _rx_crc_fail_count CSR
            _rx_crc_fail_count = CSRStatus(32, name=f"rx_crc_fail_count{i}")
            setattr(self, f"_rx_crc_fail_count{i}", _rx_crc_fail_count)
            self._rx_crc_fail_counts.append(_rx_crc_fail_count)

            # _rx_rto_fail_count
            _rx_rto_fail_count = CSRStatus(32, name=f"rx_rto_fail_count{i}")
            setattr(self, f"_rx_rto_fail_count{i}", _rx_rto_fail_count)
            self._rx_rto_fail_counts.append(_rx_rto_fail_count)

            # _unknown_addr_count
            _unknown_addr_count = CSRStatus(32, name=f"unknown_addr_count{i}")
            setattr(self, f"_unknown_addr_count{i}", _unknown_addr_count)
            self._unknown_addr_counts.append(_unknown_addr_count)

            # CSR -> *_PKT_FIFO
            self.comb += [
                # CSR --> FIFO
                self.tx_pkt_fifos[i].sink.valid.eq(self._rxtxs[i].re),
                self.tx_pkt_fifos[i].sink.data.eq(self._rxtxs[i].r),
                self._rxtxs[i].w.eq(self.rx_pkt_fifos[i].source.data),

                # _txfull and _rxempty CSRs
                self._txfulls[i].status.eq(~self.tx_pkt_fifos[i].sink.ready),
                self._rxemptys[i].status.eq(~self.rx_pkt_fifos[i].source.valid),

                If(fifo_count == i,
                   send_addr_data.eq(self._addrs[i].storage)
                )

            ]

        # Multiplexer for TX PATH
        tx_pkt_fifo_ep = stream.Endpoint([("data", 8)])
        self.tx_pkt_fifo_mux = stream.Multiplexer(layout=tx_pkt_fifo_ep.description, n=num_channels)
        self.comb += [
            self.tx_pkt_fifo_mux.sel.eq(fifo_count),
            self.tx_pkt_fifo_mux.source.connect(tx_pkt_fifo_ep)
        ]
        for i, tx_pkt_fifo in enumerate(self.tx_pkt_fifos):
            self.comb += tx_pkt_fifo.source.connect(getattr(self.tx_pkt_fifo_mux, f"sink{i}"))

        # Demultiplexer for RX PATH
        rx_pkt_fifo_ep = stream.Endpoint([("data", 8)])
        self.rx_pkt_fifo_demux = stream.Demultiplexer(layout=rx_pkt_fifo_ep.description, n=num_channels)
        self.comb += [
            self.rx_pkt_fifo_demux.sel.eq(fifo_count),
            rx_pkt_fifo_ep.connect(self.rx_pkt_fifo_demux.sink)
        ]
        for i, rx_pkt_fifo in enumerate(self.rx_pkt_fifos):
            self.comb += [
                getattr(self.rx_pkt_fifo_demux, f"source{i}").connect(rx_pkt_fifo.sink),
                rx_pkt_fifo.source.ready.eq(flush_rx_pkt_fifo[i] | self._rxtxs[i].we)
            ]

        #------------------------------------------------------------
        # Internal logic
        #------------------------------------------------------------
        # Byte counter
        count = Signal(int(log2(tx_pkt_fifo_depth)))

        self.rx_all_data = rx_all_data = Signal(1)
        rx_all_data_decode = Case(fifo_count, {
            i: [rx_all_data.eq( count == (self._txcounts[i].status-1 ) )]
            for i in range(num_channels)
        })
        self.comb += rx_all_data_decode

        # Timer
        print(f"Clock frequency {clk_freq}, baudrate:{baudrate}")
        byte_time = (clk_freq // baudrate)*10  # Clock cycles for one byte

        rto_init_max = rto_init*byte_time
        rto_max = rto*byte_time

        self.rto_init_timer = rto_init_timer = WaitTimer(rto_init_max);
        self.rto_timer      = rto_timer      = WaitTimer(rto_max);

        # CRC Generator
        crc_tx       = Signal(32)
        crc_val_prev = Signal(32)
        crc_enable   = Signal(1)
        crc_rx = Signal(32, reset_less = True)

        self.crc = crc = LiteUartCRC32(8)
        self.comb += [
            crc.ce.eq( ((tx_fifo.sink.valid & tx_fifo.sink.ready) |
                        (rx_fifo.source.valid & rx_fifo.source.ready) )
                       & crc_enable),
        ]
        self.sync += crc_val_prev.eq(crc.value)
        #------------------------------------------------------------
        # FSM
        #------------------------------------------------------------
        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            NextValue(crc.reset, 1),
            # Backpressure data from RX_FIFO
            rx_fifo.source.ready.eq(0),
            # Reset all counters
            NextValue(count, 0),
            NextValue(fifo_count, 0),
            # Wait for write 1 to START bit
            #If(self._start.we, # Commented out by LuanVT 06/18/2025
            If(self._start.re, # FIXME: This will be fixed in the future
                NextState("SEND-ADDR"),
                NextValue(crc_enable, 1),
                NextValue(crc.reset, 0),
            ),
        )

        fsm.act("SEND-ADDR",
            crc.data.eq(tx_fifo.sink.data),
            tx_fifo.sink.valid.eq(1),
            tx_fifo.sink.data.eq(send_addr_data),
            If(tx_fifo.sink.ready,
               NextState("SEND-DATA")
            ),
            NextValue(self._txcomp.status, 0)
        )

        fsm.act("SEND-DATA",
            crc.data.eq(tx_fifo.sink.data),
            tx_pkt_fifo_ep.connect(tx_fifo.sink), # TX_PKT_MUX -> TX_FIFO

            # Byte counter
            If(tx_fifo.sink.valid & tx_fifo.sink.ready,
               NextValue(count, count + 1)
            ),

            # When Packet FIFO empty move to SEND-CRC
            If(~tx_fifo.sink.valid,
               Case(fifo_count, {
                    i: NextValue(self._txcounts[i].status, count)
                    for i in range(num_channels)
               }),
               # Reset counter
               NextValue(count, 0),
               NextState("SEND-CRC"),
               NextValue(crc_tx, crc_val_prev),
               NextValue(crc_enable, 0)
            )
        )

        fsm.act("SEND-CRC",
            tx_fifo.sink.valid.eq(1),
            tx_fifo.sink.data.eq((crc_tx >> (count<<3)) & 0xFF),

            # Increment Count until 3
            If(tx_fifo.sink.valid & tx_fifo.sink.ready,
               NextValue(count, count + 1),
               # Send all CRC move to WAIT-RTO-INIT
               If(count == (4-1),
                  NextValue(count, 0),
                  NextState("WAIT-SEND-COMP"),
                  NextValue(crc.reset, 1),
                  )
            )
        )


        # rto_timer_wait = Signal(1)
        rto_init_timer_wait = Signal(1)

        self.comb += [#rto_timer.wait.eq(rto_timer_wait),
            rto_timer.wait.eq(phy.rx.fsm.ongoing("IDLE") & (fsm.ongoing("RECEIVE-ADDR") |
                                                            fsm.ongoing("RECEIVE-DATA") |
                                                            fsm.ongoing("CHECK-CRC")
                                                            )),
            rto_init_timer.wait.eq(rto_init_timer_wait)
                      ]

        fsm.act("WAIT-SEND-COMP",
            tx_fifo.sink.valid.eq(0),
            If(~tx_fifo.source.valid, # No more data in TX_FIFO
               NextState("WAIT-RTO-INIT"),
               NextValue(rto_init_timer_wait, 1),
            )
        )

        fsm.act("WAIT-RTO-INIT",

            If(rx_fifo.source.valid,
               # Enable CRC Calculation
               NextValue(crc.reset, 0),
               NextValue(crc_enable, 1),
               NextState("RECEIVE-ADDR"),
               rto_init_timer.wait.eq(0), # clear rto_init_timer
               # NextValue(rto_timer_wait, 1),
               NextValue(rto_init_timer_wait, 0),
               NextValue(self._txcomp.status, 1)
            ).Elif(rto_init_timer.done,
                rto_init_timer.wait.eq(0),
                NextValue(self._rto_init_fail.status, 1),
                If(fifo_count == (num_channels - 1),
                   NextState("IDLE"),
                ).Else(
                    NextState("SEND-ADDR"),
                    NextValue(fifo_count, fifo_count+1),
                )
            )
        )

        fsm.act("RECEIVE-ADDR",
            crc.data.eq(rx_fifo.source.data),
            # Timer enable when PHY IDLE
            # NextValue(rto_timer.wait, phy.rx.fsm.ongoing("IDLE")), # Commented out by LuanVT 06/06/2025

            rx_fifo.source.ready.eq(1),
            If(rx_fifo.source.valid,
               If(rx_fifo.source.data == send_addr_data,
                  NextState("RECEIVE-DATA"),
                  NextValue(count, 0),
               ).Else(
                  # Increase _rx_unknown_addr_count[n] CSR
                  Case(fifo_count, {
                          i: NextValue(self._unknown_addr_counts[i].status, self._unknown_addr_counts[i].status + 1)
                          for i in range(num_channels)
                  }),
                   NextState("RESET-RX-FIFO"),
               )
            ).Elif(rto_timer.done,
                If(fifo_count == num_channels-1,
                   NextState("IDLE"),
                ).Else(
                    NextState("SEND-ADDR"),
                    NextValue(fifo_count, fifo_count+1)
                ),
                # Increase _rx_rto_fail_count[n] CSR
                Case(fifo_count, {
                  i: NextValue(self._rx_rto_fail_counts[i].status, self._rx_rto_fail_counts[i].status + 1)
                  for i in range(num_channels)
                }),
            )
        )

        fsm.act("RECEIVE-DATA",
            crc.data.eq(rx_fifo.source.data),
            # Timer enable when PHY IDLE
            # NextValue(rto_timer.wait, phy.rx.fsm.ongoing("IDLE")), # Commented out by LuanVT 06/06/2025
            rx_fifo.source.connect(rx_pkt_fifo_ep),

            If(rx_fifo.source.valid & rx_fifo.source.ready,
               NextValue(count, count + 1),
               If(rx_all_data,
                  NextState("CHECK-CRC"),
                  NextValue(count, 0),
                  NextValue(crc_enable, 0),
                  # Capture RX crc
                  NextValue(crc_rx, crc.value),
                  NextValue(crc.reset, 1),
                )
            ).Elif(rto_timer.done,
                If(fifo_count == num_channels-1,
                   NextState("IDLE"),
                ).Else(
                    NextState("SEND-ADDR"),
                    NextValue(fifo_count, fifo_count+1),
                ),
                # Increase _rx_rto_fail_count[n] CSR
                Case(fifo_count, {
                  i: NextValue(self._rx_rto_fail_counts[i].status, self._rx_rto_fail_counts[i].status + 1)
                  for i in range(num_channels)
                }),
            )
        )

        fsm.act("CHECK-CRC",

            rx_pkt_fifo_ep.valid.eq(0),
            rx_fifo.source.ready.eq(1),
            If(rx_fifo.source.valid,
               # byte counter
               NextValue(count, count + 1),
               # byte compare
               If( ((crc_rx >> (count << 3)) & 0xFF) != rx_fifo.source.data,
                  NextState("RESET-RX-FIFO"),
                  NextValue(crc.reset, 1),
                  # Increase _rx_crc_fail_count[n] CSR
                  Case(fifo_count, {
                    i: NextValue(self._rx_crc_fail_counts[i].status, self._rx_crc_fail_counts[i].status + 1)
                    for i in range(num_channels)
                  }),
                ),
               # No error
               If(count == (4-1),
                  If(fifo_count == num_channels-1,
                     NextState("IDLE"),
                  ).Else(
                      NextState("SEND-ADDR"),
                      NextValue(fifo_count, fifo_count+1),
                      NextValue(count, 0),
                      NextValue(crc.reset, 0),
                      NextValue(crc_enable, 1)
                  ),
                  # NextValue(rto_timer_wait, 0),
                  Case(fifo_count, {
                          i: NextValue(self._rxcounts[i].status, self._txcounts[i].status)
                          for i in range(num_channels)
                  }),
                )
            ).Elif(rto_timer.done,
                If(fifo_count == num_channels-1,
                   NextState("IDLE"),
                ).Else(
                    NextState("SEND-ADDR"),
                    NextValue(fifo_count, fifo_count+1),
                    NextValue(crc.reset, 0),
                    NextValue(crc_enable, 1)
                ),
                # NextValue(rto_timer.wait, 0), # Commented out by LuanVT 06/06/2025
            )
        )

        fsm.act("RESET-RX-FIFO",
            # rto_timer.wait.eq(0), # Commented out by LuanVT 06/06/2025
            rx_fifo.source.ready.eq(1),
            # Flush rx_pkt_fifo
    		Case(fifo_count, {
                i: [flush_rx_pkt_fifo[i].eq(i == fifo_count)]
    		    for i in range(num_channels)
    		}),

            If(~rx_fifo.source.valid & ~rx_pkt_fifo.source.valid,
               If(fifo_count == num_channels-1,
                  NextState("IDLE"),
                ).Else(
                    NextState("SEND-ADDR"),
                    NextValue(fifo_count, fifo_count+1),
                    NextValue(count, 0),
                    NextValue(crc.reset, 0)
                ),
            )
        )

        # TODO: Add State Check TX-FIFO not empty before SEND-TX

        # FSM Control logic

    def add_auto_tx_flush(self, sys_clk_freq, timeout=1e-2, interval=2):
        # Add automatic TX flush when ready is not active for a long time (timeout), this can prevent
        # stalling the UART (and thus CPU) when the PHY is not operational at startup.

        flush_ep    = stream.Endpoint([("data", 8)])
        flush_count = Signal(int(log2(interval)))

        # Insert Flush Endpoint between TX FIFO and Source.
        self.comb += self.tx_fifo.source.connect(flush_ep)
        self.comb += flush_ep.connect(self.source)

        # Flush TX FIFO when Source.ready is inactive for timeout (with interval cycles between
        # each ready).
        self.timer = timer = WaitTimer(timeout*sys_clk_freq)
        self.comb += timer.wait.eq(~self.source.ready)
        self.sync += flush_count.eq(flush_count + 1)
        self.comb += If(timer.done, flush_ep.ready.eq(flush_count == 0))
        #self.sync += If(flush_ep.valid & flush_ep.ready, Display("%c", flush_ep.data))
