Power Management
================

Deep Sleep
----------

Use esp_deep_sleep_start to enter deep sleep. The chip wakes from the RTC timer
or an external GPIO. RTC memory keeps its contents across the reset.

Light Sleep
-----------

Use esp_light_sleep_start to enter light sleep. RAM is retained and the CPU
resumes execution after the wake-up event.
