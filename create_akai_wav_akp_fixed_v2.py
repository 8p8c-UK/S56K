import os
import wave
import struct
from pathlib import Path
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

def read_akp_file(file_path):
    """Parse an .akp file to extract referenced WAV files and validate structure."""
    try:
        with open(file_path, 'rb') as f:
            header = f.read(4)
            if header != b'RIFF':
                return {'file': file_path, 'valid': False, 'wavs': [], 'issues': ['Invalid RIFF header']}
            
            f.seek(4, 1)
            wav_files = []
            issues = []
            chunk_count = 0
            expected_chunks = {b'INST', b'KGRP', b'PRG#', b'ENVL', b'FILT', b'LFO#', b'FXRT', b'OUTP', b'LIST', b'smpl'}
            
            while True:
                try:
                    chunk_id = f.read(4)
                    if not chunk_id:
                        break
                    chunk_size = struct.unpack('<I', f.read(4))[0]
                    chunk_count += 1
                    
                    if chunk_id not in expected_chunks:
                        issues.append(f"Unknown chunk ID: {chunk_id.decode('ascii', errors='ignore')}")
                    
                    if chunk_id == b'KGRP':
                        chunk_data = f.read(chunk_size)
                        i = 0
                        while i < len(chunk_data):
                            start = i
                            while i < len(chunk_data) and chunk_data[i] != 0:
                                i += 1
                            if i > start:
                                wav_name = chunk_data[start:i].decode('ascii', errors='ignore')
                                if wav_name.lower().endswith('.wav'):
                                    wav_files.append(wav_name)
                            i += 1
                    else:
                        f.seek(chunk_size, 1)
                
                except struct.error:
                    issues.append("Error parsing chunk size")
                    break
            
            if chunk_count == 0:
                issues.append("No valid chunks found")
            
            return {
                'file': file_path,
                'valid': len(issues) == 0 and wav_files,
                'wavs': wav_files,
                'issues': issues if issues else ['Valid .akp structure']
            }
    except Exception as e:
        return {
            'file': file_path,
            'valid': False,
            'wavs': [],
            'issues': [f"Error reading .akp file: {str(e)}"]
        }

def check_wav_compliance(file_path):
    """Check if a WAV file meets Akai sampler requirements and gather metadata."""
    try:
        with wave.open(file_path, 'rb') as wav_file:
            channels = wav_file.getnchannels()
            sample_width = wav_file.getsampwidth() * 8
            sample_rate = wav_file.getframerate()
            compression = wav_file.getcomptype()

            is_compliant = True
            issues = []

            if compression != 'NONE':
                is_compliant = False
                issues.append(f"Compression type '{compression}' not supported; must be PCM (uncompressed).")
            
            if sample_width not in [16, 24]:
                is_compliant = False
                issues.append(f"Bit depth {sample_width}-bit not supported; must be 16-bit or 24-bit.")
            
            if channels not in [1, 2]:
                is_compliant = False
                issues.append(f"{channels} channels not supported; must be mono (1) or stereo (2).")
            
            if sample_rate not in [44100, 48000, 96000]:
                issues.append(f"Sample rate {sample_rate}Hz may not be supported; common rates are 44100, 48000, or 96000 Hz.")

            return {
                'file': file_path,
                'compliant': is_compliant,
                'channels': channels,
                'bit_depth': sample_width,
                'sample_rate': sample_rate,
                'issues': issues if issues else ['Compliant with Akai WAV requirements.']
            }
    except wave.Error as e:
        return {
            'file': file_path,
            'compliant': False,
            'issues': [f"Invalid WAV file: {str(e)}"]
        }
    except Exception as e:
        return {
            'file': file_path,
            'compliant': False,
            'issues': [f"Error reading file: {str(e)}"]
        }

def create_akp_file(wav_files, output_akp_path):
    """Create an .akp file for the given compliant WAV files, compatible with LinuxSampler."""
    try:
        with open(output_akp_path, 'wb') as f:
            # Write RIFF header (size set to 0 as per Akai spec)
            f.write(b'RIFF')
            f.write(struct.pack('<I', 0))

            # INST chunk (Instrument name)
            inst_name = b"GeneratedProgram"
            inst_data = inst_name + b'\0'
            if len(inst_data) % 2:  # Pad to even bytes
                inst_data += b'\0'
            f.write(b'INST')
            f.write(struct.pack('<I', len(inst_data)))
            f.write(inst_data)

            # PRG# chunk (Program number, default 0)
            prg_data = struct.pack('<I', 0)
            f.write(b'PRG#')
            f.write(struct.pack('<I', len(prg_data)))
            f.write(prg_data)

            # smpl chunk (Sample metadata for libgig compatibility)
            smpl_data = b''
            for i, wav in enumerate(wav_files):
                wav_info = check_wav_compliance(os.path.join(os.path.dirname(output_akp_path), wav))
                sample_rate = wav_info.get('sample_rate', 44100)
                bit_depth = wav_info.get('bit_depth', 16)
                channels = wav_info.get('channels', 1)
                smpl_data += (
                    struct.pack('<I', i + 1) +  # Sample ID
                    wav.encode('ascii') + b'\0' +  # Sample name
                    struct.pack('<I', sample_rate) +  # Sample rate
                    struct.pack('<H', bit_depth) +  # Bit depth
                    struct.pack('<H', channels) +  # Channels
                    struct.pack('<I', 0) +  # Loop start (no loop)
                    struct.pack('<I', 0) +  # Loop end
                    struct.pack('<B', 0)  # Loop type (0 = no loop)
                )
                if len(smpl_data) % 2:  # Pad to even bytes
                    smpl_data += b'\0'
            f.write(b'smpl')
            f.write(struct.pack('<I', len(smpl_data)))
            f.write(smpl_data)

            # KGRP chunks (one per WAV file)
            for i, wav in enumerate(wav_files):
                kgrp_data = (
                    struct.pack('<B', i + 1) +  # Keygroup number
                    wav.encode('ascii') + b'\0' +  # WAV filename
                    struct.pack('<B', 0) +  # Low key (C-2, MIDI 0)
                    struct.pack('<B', 127) +  # High key (G8, MIDI 127)
                    struct.pack('<B', 0) +  # Low velocity
                    struct.pack('<B', 127) +  # High velocity
                    struct.pack('<h', 0)  # Tune (cents, default 0)
                )
                if len(kgrp_data) % 2:  # Pad to even bytes
                    kgrp_data += b'\0'
                f.write(b'KGRP')
                f.write(struct.pack('<I', len(kgrp_data)))
                f.write(kgrp_data)

            # ENVL chunk (default amplitude envelope: instant attack, no decay, full sustain, instant release)
            envl_data = struct.pack('<HHHH', 0, 0, 1000, 0)  # Attack, Decay, Sustain, Release (ms)
            f.write(b'ENVL')
            f.write(struct.pack('<I', len(envl_data)))
            f.write(envl_data)

            # FILT chunk (no filter)
            filt_data = struct.pack('<B', 0)  # Filter type: 0 = none
            f.write(b'FILT')
            f.write(struct.pack('<I', len(filt_data)))
            f.write(filt_data)

            # LIST chunk with adtl, labl, and kgrp sub-chunks
            list_data = b'adtl'
            for i, wav in enumerate(wav_files):
                # labl sub-chunk (sample label)
                labl_data = struct.pack('<I', i + 1) + wav.encode('ascii') + b'\0'
                if len(labl_data) % 2:
                    labl_data += b'\0'
                list_data += b'labl' + struct.pack('<I', len(labl_data)) + labl_data
                # kgrp sub-chunk (keygroup reference)
                kgrp_ref = struct.pack('<I', i + 1)
                list_data += b'kgrp' + struct.pack('<I', len(kgrp_ref)) + kgrp_ref
            if len(list_data) % 2:  # Pad to even bytes
                list_data += b'\0'
            f.write(b'LIST')
            f.write(struct.pack('<I', len(list_data)))
            f.write(list_data)

        logger.info(f"Created .akp file: {output_akp_path}")
        return {'file': output_akp_path, 'status': 'Created successfully', 'issues': []}
    except Exception as e:
        return {'file': output_akp_path, 'status': 'Failed to create', 'issues': [f"Error creating .akp: {str(e)}"]}

def scan_directory(directory):
    """Scan a directory for WAV and .akp files, validate them, and check WAV existence."""
    results = {
        'wav_compliant': [],
        'wav_non_compliant': [],
        'akp_valid': [],
        'akp_invalid': [],
        'akp_wav_missing': {},
        'akp_created': []
    }
    
    if not os.path.isdir(directory):
        logger.error(f"Directory '{directory}' does not exist.")
        return results

    wav_files = set()
    for root, _, files in os.walk(directory):
        for file in files:
            if file.lower().endswith('.wav'):
                wav_files.add(file.lower())

    compliant_wav_paths = []
    for root, _, files in os.walk(directory):
        for file in files:
            file_path = os.path.join(root, file)
            if file.lower().endswith('.wav'):
                result = check_wav_compliance(file_path)
                if result['compliant']:
                    results['wav_compliant'].append(result)
                    compliant_wav_paths.append(file_path)
                else:
                    results['wav_non_compliant'].append(result)
            elif file.lower().endswith('.akp'):
                akp_result = read_akp_file(file_path)
                if akp_result['valid']:
                    results['akp_valid'].append(akp_result)
                else:
                    results['akp_invalid'].append(akp_result)
                
                missing_wavs = []
                for wav in akp_result['wavs']:
                    if wav.lower() not in wav_files:
                        missing_wavs.append(wav)
                if missing_wavs:
                    results['akp_wav_missing'][file_path] = missing_wavs
    
    if compliant_wav_paths:
        akp_path = os.path.join(directory, "GeneratedProgram.akp")
        wav_filenames = [os.path.basename(path) for path in compliant_wav_paths]
        akp_result = create_akp_file(wav_filenames, akp_path)
        results['akp_created'].append(akp_result)
    
    return results

def generate_report(results, output_file):
    """Generate a markdown report of WAV and .akp file compliance and creation."""
    report = "# Akai WAV and .akp File Compliance Report\n\n"
    report += f"Generated on: {Path(__file__).name}\n\n"
    
    report += "## Compliant WAV Files\n"
    if not results['wav_compliant']:
        report += "No compliant WAV files found.\n"
    else:
        for result in results['wav_compliant']:
            report += f"- **{result['file']}**\n"
            report += f"  - Channels: {result['channels']} ({'Mono' if result['channels'] == 1 else 'Stereo'})\n"
            report += f"  - Bit Depth: {result['bit_depth']}-bit\n"
            report += f"  - Sample Rate: {result['sample_rate']} Hz\n"
            report += f"  - Status: {result['issues'][0]}\n\n"

    report += "## Non-Compliant WAV Files\n"
    if not results['wav_non_compliant']:
        report += "No non-compliant WAV files found.\n"
    else:
        for result in results['wav_non_compliant']:
            report += f"- **{result['file']}**\n"
            for issue in result['issues']:
                report += f"  - Issue: {issue}\n"
            report += "\n"

    report += "## Valid .akp Files\n"
    if not results['akp_valid']:
        report += "No valid .akp files found.\n"
    else:
        for result in results['akp_valid']:
            report += f"- **{result['file']}**\n"
            report += f"  - Status: {result['issues'][0]}\n"
            report += f"  - Referenced WAVs: {', '.join(result['wavs']) or 'None'}\n\n"

    report += "## Invalid .akp Files\n"
    if not results['akp_invalid']:
        report += "No invalid .akp files found.\n"
    else:
        for result in results['akp_invalid']:
            report += f"- **{result['file']}**\n"
            for issue in result['issues']:
                report += f"  - Issue: {issue}\n"
            report += "\n"

    report += "## .akp Files with Missing WAV References\n"
    if not results['akp_wav_missing']:
        report += "No .akp files with missing WAV references found.\n"
    else:
        for akp_file, missing_wavs in results['akp_wav_missing'].items():
            report += f"- **{akp_file}**\n"
            for wav in missing_wavs:
                report += f"  - Missing WAV: {wav}\n"
            report += "\n"

    report += "## Created .akp Files\n"
    if not results['akp_created']:
        report += "No .akp files created.\n"
    else:
        for result in results['akp_created']:
            report += f"- **{result['file']}**\n"
            report += f"  - Status: {result['status']}\n"
            for issue in result['issues']:
                report += f"  - Issue: {issue}\n"
            report += "\n"

    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(report)
    logger.info(f"Report generated: {output_file}")

def main():
    directory = input("Enter the directory path to scan for WAV and .akp files: ") or "/media/user/DATA/Samples/proteus2"
    output_file = "akai_wav_akp_compliance_report.md"
    
    logger.info(f"Scanning directory: {directory}")
    results = scan_directory(directory)
    
    logger.info(f"Found {len(results['wav_compliant'])} compliant and {len(results['wav_non_compliant'])} non-compliant WAV files.")
    logger.info(f"Found {len(results['akp_valid'])} valid and {len(results['akp_invalid'])} invalid .akp files.")
    logger.info(f"Found {len(results['akp_wav_missing'])} .akp files with missing WAV references.")
    logger.info(f"Created {len(results['akp_created'])} .akp files.")
    generate_report(results, output_file)

if __name__ == "__main__":
    main()