set(piano_input_sources "")
if(CONFIG_PIANO_USB_MIDI_INPUT)
    list(APPEND piano_input_sources "piano_input.c"
        "../experimental/midi_host_input.c" "../experimental/midi_host_descriptor.c"
        "../experimental/midi_host_batch.c" "../experimental/midi_packet.c")
endif()
if(CONFIG_PIANO_INPUT_LIGHT_ECHO)
    list(APPEND piano_input_sources "piano_lights.c" "../experimental/piano_light_frame.c")
endif()

if(CONFIG_PIANO_WUYA_BENCH)
    list(APPEND piano_input_sources "../experimental/practice_controller.c"
        "../experimental/practice_session.c" "../experimental/practice_input_sequence.c")
endif()

if(CONFIG_PIANO_QUALITY_CHECK)
    list(APPEND piano_input_sources "quality_link.c" "practice_score.c"
        "../experimental/practice_score_page.c"
        "../experimental/quality_check.c" "../experimental/quality_report.c"
        "../experimental/quality_follow.c" "../experimental/practice_session.c"
        "../experimental/practice_input_sequence.c")
endif()

if(CONFIG_PIANO_INPUT_LIGHT_ECHO OR CONFIG_PIANO_QUALITY_CHECK)
    list(APPEND piano_input_sources "../experimental/piano_key_mapping.c" "piano_calibration.c")
endif()

idf_component_register(
    SRCS
        "main.c"
        "board_info.c"
        "status_led.c"
        "log_ring.c"
        "device_id.c"
        "wifi_sta.c"
        "cloud_client.c"
        "ota_update.c"
        "manifest_verify.c"
        "self_test.c"
        "console_cmd.c"
        ${piano_input_sources}
    INCLUDE_DIRS "." "../experimental"
    REQUIRES
        usb
        nvs_flash
        esp_wifi
        esp_netif
        esp_event
        esp_timer
        esp_http_client
        esp_https_ota
        app_update
        bootloader_support
        esp_app_format
        esp_partition
        esp_psram
        esp_hw_support
        esp_system
        spi_flash
        console
        driver
        json
        mbedtls
        esp-tls
        freertos
)
