#!/usr/bin/env -S PYTHONPATH=../../../tools/extract-utils python3
#
# SPDX-FileCopyrightText: 2024 The LineageOS Project
# SPDX-License-Identifier: Apache-2.0
#

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / 'sm8450-common/audio')
)
from dolby_acdb import dolby_speaker_tuning_fixup

from extract_utils.fixups_blob import (
    BlobFixupCtx,
    File,
    blob_fixup,
    blob_fixups_user_type,
)
from extract_utils.fixups_lib import (
    lib_fixups,
)
from extract_utils.main import (
    ExtractUtils,
    ExtractUtilsModule,
)
from extract_utils.tools import (
    llvm_objdump_path,
)
from extract_utils.utils import (
    run_cmd,
)

namespace_imports = [
    'device/xiaomi/sm8450-common',
    'hardware/qcom-caf/sm8450',
    'hardware/xiaomi',
    'vendor/qcom/opensource/commonsys-intf/display',
    'vendor/xiaomi/sm8450-common',
]


def blob_fixup_graphic_buffer_size(
    ctx: BlobFixupCtx,
    file: File,
    file_path: str,
    disassemble_symbols: [str],
    *args,
    **kwargs,
):
    for line in run_cmd(
        [
            llvm_objdump_path,
            f'--disassemble-symbols={",".join(disassemble_symbols)}',
            file_path,
        ]
    ).splitlines():
        line = line.split(maxsplit=5)
        if len(line) != 6:
            continue

        # The size of GraphicBuffer changed from 0x100 to 0xd30
        offset, _, instruction, register, value, _ = line
        if instruction == 'mov' and register[:-1] == 'w0' and value == '#0x100':
            with open(file_path, 'rb+') as f:
                f.seek(int(offset[:-1], 16))
                f.write(b'\x00\xa6\x81\x52')  # AArch64 mov w0, #0xd30


# The 16:9 sensor mode has placeholder black levels for photos, which breaks the
# white balance in the dark. Use the data of the default mode instead.
# File offsets of the data offsets in the symbol table
TUNING_DATA_OFFSETS = {
    0x991B84: 0x6C2,
    0x991C64: 0x6C2,
    0x991F3C: 0x1C66,
    0x99201C: 0x1C8E,
    0x9920FC: 0x1CB6,
    0x9921DC: 0x1CDE,
    0x9922BC: 0x1D06,
    0x99239C: 0x1D2E,
    0x99247C: 0x1D56,
    0x99255C: 0x1D7E,
    0x99263C: 0x1DA6,
    0x99271C: 0x1DA6,
}
TUNING_CRC = 0x27DF57B4


def blob_fixup_black_level(
    ctx: BlobFixupCtx,
    file: File,
    file_path: str,
    *args,
    **kwargs,
):
    with open(file_path, 'rb+') as f:
        data = bytearray(f.read())
        for position, offset in TUNING_DATA_OFFSETS.items():
            struct.pack_into('<I', data, position, offset)

        crc = zlib.crc32(data[:-4])
        if crc != TUNING_CRC:
            raise ValueError(f'Unexpected version of {file_path}')
        struct.pack_into('<I', data, len(data) - 4, crc)

        f.seek(0)
        f.write(data)


blob_fixups: blob_fixups_user_type = {
    'vendor/etc/acdbdata/waipio_mtp/Tutu_acdb_cal.acdb': dolby_speaker_tuning_fixup(),
    'vendor/etc/camera/camxoverridesettings.txt': blob_fixup().regex_replace(
        'algoSDKEnabled=FALSE', 'algoSDKEnabled=TRUE'
    ),
    (
        'vendor/etc/camera/mondrian_enhance_motiontuning.xml',
        'vendor/etc/camera/mondrian_motiontuning.xml',
    ): blob_fixup().regex_replace('xml=version', 'xml version'),
    'vendor/etc/camera/pureView_parameter.xml': blob_fixup().regex_replace(
        r'=([0-9]+)>', r'="\1">'
    ),
    'vendor/etc/camera/xiaomi/miviinfo.json': blob_fixup()
    .regex_replace(
        r'"AppList": (\[[^]]*\])', r'"mivi_app_whiteList": {"PackageName": \1}'
    )
    .regex_replace(r'com\.xiaomi\.camera\.sample', 'org.lineageos.camera.extensions'),
    'vendor/lib64/camera/com.qti.tuned.mondrian_sunny_ov64b40_wide_i.bin': blob_fixup().call(
        blob_fixup_black_level
    ),
    (
        'vendor/bin/hw/vendor.qti.camera.provider@2.7-service_64',
        'vendor/lib64/camx.device@3.4-ext-impl.so',
        'vendor/lib64/camx.device@3.5-ext-impl.so',
        'vendor/lib64/camx.device@3.6-ext-impl.so',
        'vendor/lib64/camx.provider@2.4-external.so',
        'vendor/lib64/camx.provider@2.4-impl.so',
        'vendor/lib64/camx.provider@2.4-legacy.so',
        'vendor/lib64/camx.provider@2.5-external.so',
        'vendor/lib64/camx.provider@2.5-legacy.so',
        'vendor/lib64/camx.provider@2.6-legacy.so',
        'vendor/lib64/camx.provider@2.7-legacy.so',
        'vendor/lib64/com.qti.feature2.anchorsync.so',
    ): blob_fixup().replace_needed('libtinyxml2.so', 'libtinyxml2-v34.so'),
    # Keep the night tuning for other apps instead of switching to the raw HDR
    # tuning (75 and 76), which does not exist for this device
    'vendor/lib64/com.qti.feature2.generic.so': blob_fixup()
    .sig_replace(
        '69 09 80 52 21 5C 3D 91 88 0E 40 F9 E9 CF 00 B9',
        '69 09 80 52 21 5C 3D 91 88 0E 40 F9 1F 20 03 D5',
    )
    .sig_replace('88 09 80 52 E8 CF 00 B9', '88 09 80 52 1F 20 03 D5'),
    (
        'vendor/lib64/hw/com.qti.chi.override.so',
        'vendor/lib64/libcamxcommonutils.so',
        'vendor/lib64/libmialgoengine.so',
    ): blob_fixup().add_needed('libprocessgroup_shim.so'),
    'vendor/lib64/libcamximageformatutils.so': blob_fixup().replace_needed(
        'vendor.qti.hardware.display.config-V2-ndk_platform.so',
        'vendor.qti.hardware.display.config-V2-ndk.so',
    ),
    'vendor/lib64/libcom.xiaomi.grallocutils.so': blob_fixup().call(
        blob_fixup_graphic_buffer_size,
        [
            '_Z21allocateGraphicBufferjjim',
            '_Z29createGraphicBufferFromHandlejjimjPK13native_handle',
            '_ZN12GrallocUtils19createGrallocBufferEjjimjPK13native_handleP16GrallocBufHandle',
        ],
    ),
    (
        'vendor/lib64/libMiVideoFilter.so',
        'vendor/lib64/libTrueSight.so',
        'vendor/lib64/libalAILDC.so',
        'vendor/lib64/libalLDC.so',
        'vendor/lib64/libalhLDC.so',
    ): blob_fixup()
    .clear_symbol_version('AHardwareBuffer_allocate')
    .clear_symbol_version('AHardwareBuffer_describe')
    .clear_symbol_version('AHardwareBuffer_lock')
    .clear_symbol_version('AHardwareBuffer_lockPlanes')
    .clear_symbol_version('AHardwareBuffer_release')
    .clear_symbol_version('AHardwareBuffer_unlock'),
}

module = ExtractUtilsModule(
    'mondrian',
    'xiaomi',
    blob_fixups=blob_fixups,
    lib_fixups=lib_fixups,
    namespace_imports=namespace_imports,
    add_firmware_proprietary_file=True,
)

if __name__ == '__main__':
    utils = ExtractUtils.device_with_common(
        module, 'sm8450-common', module.vendor
    )
    utils.run()
