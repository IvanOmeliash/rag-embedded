UART
====

UART Intro
----------

The Universal Asynchronous Receiver Transmitter peripheral handles serial
communication. Use uart_driver_install to install the driver for a port and
configure the baud rate.

UART Pins
---------

Call uart_set_pin to route TX and RX to chosen GPIO numbers such as GPIO_NUM_1
and GPIO_NUM_3. The function uart_set_pins sets all pins at once.
