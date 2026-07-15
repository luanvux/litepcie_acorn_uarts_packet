/* SPDX-License-Identifier: BSD-2-Clause
 *
 * LitePCIe util
 *
 * This file is part of LitePCIe.
 *
 * Copyright (C) 2018-2023 / EnjoyDigital  / florent@enjoy-digital.fr
 *
 */

#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#include <inttypes.h>
#include <unistd.h>
#include <fcntl.h>
#include <signal.h>
#include <time.h>
#include <pthread.h>
#include "liblitepcie.h"
#include "assert.h"

/* Parameters */
/*------------*/

#define NB_UART 1  // Number of UARTs to test
#define NB_CHANNELS 4  // Number of channels per UART 4
#define ARRAY_SIZE 16 

/* Constants */
/*------------*/

#define OFF_RXTX       0x00
#define OFF_TXFULL     0x04
#define OFF_RXEMPTY    0x08
#define OFF_EV_STATUS  0x0c
#define OFF_EV_PENDING 0x10
#define OFF_EV_ENABLE  0x14

/* Variables */
/*-----------*/

static char litepcie_device[1024];

/* UART */
/*------*/

/* Structure to pass UART info to threads */
typedef struct {
    int uart_num;            /* UART number for logging */
    uint32_t uart_base_addr; /* Physical UART base address */
    uint32_t loopback_addr;  /* CSR Loopback base address */
} uart_test_t;


/* Function to Send a Byte */
static void uart_test_putchar(int fd, uart_test_t *uart, uint8_t c)
{
    /* wait until fifo is not full */
    while (litepcie_readl(fd, CSR_UART_UART_CORE_TXFULL0_ADDR)) {
        usleep(1);
    }

    /* write caracter to FIFO */
    printf("UART%d: Writing byte 0x%02x\n", uart->uart_num, c);
    litepcie_writel(fd, CSR_UART_UART_CORE_RXTX0_ADDR, c);
}

/* Function to Send a Byte to a specific UART channel */
static void uart_test_putchar_ch(int fd, uart_test_t *uart, uint8_t c, int ch)
{
    uint32_t txfull_addr = CSR_UART_UART_CORE_TXFULL0_ADDR + (ch * 0x24); // 0x24 offset per channel
    uint32_t rxtx_addr   = CSR_UART_UART_CORE_RXTX0_ADDR   + (ch * 0x24);
    while (litepcie_readl(fd, txfull_addr)) {
        usleep(1);
    }
    printf("UART%d: Writing byte 0x%02x to channel %d\n", uart->uart_num, c, ch);
    litepcie_writel(fd, rxtx_addr, c);
}

/* Function to Set the Address for a specific UART channel */
static void uart_test_setaddr_ch(int fd, uart_test_t *uart, uint8_t addr, int ch)
{
    uint32_t addr_addr = CSR_UART_UART_CORE_ADDR0_ADDR + (ch * 0x24); // 0x24 offset per channel
    printf("UART%d: Setting address 0x%02x to channel %d\n", uart->uart_num, addr, ch);
    litepcie_writel(fd, addr_addr, addr);
}

/* Function to Enable Transmitter */
static void uart_test_enable_transmitter(int fd, uart_test_t *uart)
{
    printf("UART%d: Enabling transmitter\n", uart->uart_num);
    litepcie_writel(fd, CSR_UART_UART_CORE_START_ADDR, 1);
}


/* Function to Read a Byte */
static uint8_t uart_test_getchar(int fd, uart_test_t *uart)
{
    uint32_t timeout = 0;
    /* wait until read FIFO is not empty */
    while (litepcie_readl(fd, CSR_UART_UART_CORE_RXEMPTY0_ADDR)) {
        usleep(1);
        // timeout++;
        // if (timeout == 1000)
        //     break;
    }

    /* read a caracter to FIFO */
    uint8_t data = (uint8_t)litepcie_readl(fd, CSR_UART_UART_CORE_RXTX0_ADDR);
    printf("UART%d: Read byte 0x%02x\n", uart->uart_num, data);
    return data;
}

/* Function to Flush Rx buffer */
static void uart_test_flush(int fd, uart_test_t *uart)
{
    /* wait until read FIFO is not empty */
    while (!litepcie_readl(fd, CSR_UART_UART_CORE_RXEMPTY0_ADDR)) {
        /* read character from FIFO */
        (void)litepcie_readl(fd, CSR_UART_UART_CORE_RXTX0_ADDR);
    }
}

/* Function to Flush Rx buffer for a specific channel */
static void uart_test_flush_ch(int fd, uart_test_t *uart, int ch)
{
    uint32_t rxempty_addr = CSR_UART_UART_CORE_RXEMPTY0_ADDR + (ch * 0x24); // 0x24 offset per channel
    uint32_t rxtx_addr    = CSR_UART_UART_CORE_RXTX0_ADDR    + (ch * 0x24);
    /* wait until read FIFO is not empty */
    while (!litepcie_readl(fd, rxempty_addr)) {
        /* read character from FIFO */
        (void)litepcie_readl(fd, rxtx_addr);
    }
}

/* Function to Read a Byte from a specific UART channel */
static uint8_t uart_test_getchar_ch(int fd, uart_test_t *uart, int ch)
{
    uint32_t rxempty_addr = CSR_UART_UART_CORE_RXEMPTY0_ADDR + (ch * 0x24); // 0x24 offset per channel
    uint32_t rxtx_addr    = CSR_UART_UART_CORE_RXTX0_ADDR    + (ch * 0x24);
    while (litepcie_readl(fd, rxempty_addr)) {
        usleep(1);
    }
    uint8_t data = (uint8_t)litepcie_readl(fd, rxtx_addr);
    printf("UART%d: Read byte 0x%02x from channel %d\n", uart->uart_num, data, ch);
    return data;
}

/* Function to test a single UART in loopback mode */
static void *uart_test(void *arg)
{
    uart_test_t *test = (uart_test_t *)arg;
    int uart_num = test->uart_num;
    int fd;

    printf("UART%d: Starting test...\n", uart_num);

    // Open /dev in the thread
    fd = open(litepcie_device, O_RDWR);
    if (fd < 0) {
        printf("UART%d: Failed to open %s\n", uart_num, litepcie_device);
        return NULL;
    }
    printf("UART%d: Device opened successfully\n", uart_num);

    int errors = 0;
    const int iterations = 1000;  // Number of full pattern tests

    // Use pointers for each channel's array
    uint8_t *randomArray[NB_CHANNELS];
    int randomArraySize[NB_CHANNELS];

    /* Seed the random number generator */
    srand((unsigned int) time(NULL));

    /* Dynamically allocate and fill the array for each channel */
    for (int ch = 0; ch < NB_CHANNELS; ch++) {
        randomArraySize[ch] = (rand() % (ARRAY_SIZE)) + 1; // size between 1 and 16
        assert(randomArraySize[ch] >= 1 && randomArraySize[ch] <= ARRAY_SIZE);
        randomArray[ch] = malloc(randomArraySize[ch] * sizeof(uint8_t));
        for (int i = 0; i < randomArraySize[ch]; i++) {
            randomArray[ch][i] = (uint8_t)(rand() % 256);
        }
        printf("UART: Channel %d, random size = %d\n", ch, randomArraySize[ch]);
    }

    printf("UART%d: Enabling loopback mode\n", uart_num);
    /* Enable loopback Mode. */
    litepcie_writel(fd, test->loopback_addr, 1);


    for (int i = 0; i < iterations; i++) {

        // uart_test_flush(fd, test);
        printf("UART%d: Starting iteration %d\n", uart_num, i);

        // Loop over all channels
        for (int ch = 0; ch < NB_CHANNELS; ch++) {

            // Flush data for each channel
            uart_test_flush_ch(fd, test, ch);

            // Set address for each channel
            uint8_t rand_ch = (rand() % 256);
            uart_test_setaddr_ch(fd, test, rand_ch, ch);

            // TX Routine for this channel
            for (int j = 0; j < randomArraySize[ch]; j++) {
                /* Send the entire test pattern to channel ch */
                uart_test_putchar_ch(fd, test, randomArray[ch][j], ch);
            }
        }

        // Enable transmitter to send data for this channel
        uart_test_enable_transmitter(fd, test);

        // usleep(10); // For testing RTO
        // litepcie_writel(fd, test->loopback_addr, 0);         

        /* Receive and verify the pattern immediately for this channel */
        // Loop over all channels
        for (int ch = 0; ch < NB_CHANNELS; ch++) {
            for (int j = 0; j < randomArraySize[ch]; j++) {
                uint8_t received = uart_test_getchar_ch(fd, test, ch);
                if (received != randomArray[ch][j]) {
                    printf("UART%d CH%d: Error at byte %d: sent 0x%02x, received 0x%02x\n", 
                        uart_num, ch, j, randomArray[ch][j], received);
                    errors++;
                }
            }
        }

    }

    // Free dynamically allocated memory
    for (int ch = 0; ch < NB_CHANNELS; ch++) {
        free(randomArray[ch]);
    }

    printf("UART%d: Test completed with %d errors\n",
           uart_num, errors);

    /* Disable loopback Mode. */
    printf("UART%d: Disabling loopback mode\n", uart_num);
    litepcie_writel(fd, test->loopback_addr, 0);

    close(fd);
    printf("UART%d: Test thread completed\n", uart_num);

    return NULL;
}

/* Main */
/*------*/

int main(void)
{
    printf("Starting UART test program...\n");
    
    pthread_t threads[NB_UART];
    uart_test_t uart_tests[NB_UART];

    snprintf(litepcie_device, 1024, "/dev/litepcie0");
    printf("Using device: %s\n", litepcie_device);

    // Initialize UART test structures
    for (int i = 0; i < NB_UART; i++) {
        uart_tests[i].uart_num = i;
        switch (i) {
            case 0:
                uart_tests[i].uart_base_addr = CSR_UART_BASE;
                uart_tests[i].loopback_addr = CSR_UART_LOOPBACK_ADDR;
                printf("Initialized UART0 with base addr: 0x%x, loopback addr: 0x%x\n", 
                       uart_tests[i].uart_base_addr, uart_tests[i].loopback_addr);
                break;
#ifdef CSR_UART1_UART_CORE_RXTX_ADDR
            case 1:
                uart_tests[i].uart_base_addr = CSR_UART1_UART_CORE_RXTX_ADDR;
                uart_tests[i].loopback_addr = CSR_UART1_LOOPBACK_ADDR;
                printf("Initialized UART1 with base addr: 0x%x, loopback addr: 0x%x\n", 
                       uart_tests[i].uart_base_addr, uart_tests[i].loopback_addr);
                break;
#endif
#ifdef CSR_UART2_UART_CORE_RXTX_ADDR
            case 2:
                uart_tests[i].uart_base_addr = CSR_UART2_UART_CORE_RXTX_ADDR;
                uart_tests[i].loopback_addr = CSR_UART2_LOOPBACK_ADDR;
                printf("Initialized UART2 with base addr: 0x%x, loopback addr: 0x%x\n", 
                       uart_tests[i].uart_base_addr, uart_tests[i].loopback_addr);
                break;
#endif
#ifdef CSR_UART3_UART_CORE_RXTX_ADDR
            case 3:
                uart_tests[i].uart_base_addr = CSR_UART3_UART_CORE_RXTX_ADDR;
                uart_tests[i].loopback_addr = CSR_UART3_LOOPBACK_ADDR;
                printf("Initialized UART3 with base addr: 0x%x, loopback addr: 0x%x\n", 
                       uart_tests[i].uart_base_addr, uart_tests[i].loopback_addr);
                break;
#endif
        }
    }

    printf("Creating test threads...\n");
    // Create threads to test each UART in parallel
    for (int i = 0; i < NB_UART; i++) {
        if (pthread_create(&threads[i], NULL, uart_test, &uart_tests[i]) != 0) {
            perror("pthread_create failed");
            return 1;
        }
        printf("Created thread for UART%d\n", i);
    }

    printf("Waiting for all threads to complete...\n");
    // Wait for all threads to complete
    for (int i = 0; i < NB_UART; i++) {
        pthread_join(threads[i], NULL);
        printf("Thread for UART%d completed\n", i);
    }

    printf("All UART tests completed.\n");

    return 0;
}