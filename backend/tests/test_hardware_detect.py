import subprocess
from unittest.mock import MagicMock, patch

from app.utils.hardware_detect import (
    detect_apple_silicon,
    detect_apple_silicon_tier,
    detect_hardware_tier,
    detect_physical_gpu,
    get_hardware_info,
)

# ---------------------------------------------------------------------------
# detect_physical_gpu
# ---------------------------------------------------------------------------


class TestDetectPhysicalGpu:
    @patch("app.utils.hardware_detect.shutil.which", return_value=None)
    def test_no_nvidia_smi_returns_empty(self, mock_which):
        assert detect_physical_gpu() == []

    @patch("app.utils.hardware_detect.subprocess.run")
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/bin/nvidia-smi")
    def test_single_gpu_parsed(self, mock_which, mock_run):
        mock_run.return_value = MagicMock(stdout="NVIDIA GeForce RTX 3080\n")
        result = detect_physical_gpu()
        assert result == ["NVIDIA GeForce RTX 3080"]

    @patch("app.utils.hardware_detect.subprocess.run")
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/bin/nvidia-smi")
    def test_multiple_gpus_parsed(self, mock_which, mock_run):
        mock_run.return_value = MagicMock(stdout="GPU 0\nGPU 1\n")
        assert detect_physical_gpu() == ["GPU 0", "GPU 1"]

    @patch("app.utils.hardware_detect.subprocess.run", side_effect=OSError("not found"))
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/bin/nvidia-smi")
    def test_oserror_returns_empty(self, mock_which, mock_run):
        assert detect_physical_gpu() == []

    @patch(
        "app.utils.hardware_detect.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="nvidia-smi", timeout=5),
    )
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/bin/nvidia-smi")
    def test_timeout_returns_empty(self, mock_which, mock_run):
        assert detect_physical_gpu() == []

    @patch("app.utils.hardware_detect.subprocess.run")
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/bin/nvidia-smi")
    def test_blank_lines_stripped(self, mock_which, mock_run):
        mock_run.return_value = MagicMock(stdout="\n  \nRTX 4090\n\n")
        assert detect_physical_gpu() == ["RTX 4090"]


# ---------------------------------------------------------------------------
# detect_apple_silicon
# ---------------------------------------------------------------------------


class TestDetectAppleSilicon:
    @patch("app.utils.hardware_detect.platform.system", return_value="Windows")
    def test_non_darwin_returns_none(self, mock_sys):
        assert detect_apple_silicon() is None

    @patch("app.utils.hardware_detect.platform.machine", return_value="x86_64")
    @patch("app.utils.hardware_detect.platform.system", return_value="Darwin")
    def test_non_arm64_returns_none(self, mock_sys, mock_machine):
        assert detect_apple_silicon() is None

    @patch("app.utils.hardware_detect.subprocess.run")
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/sbin/sysctl")
    @patch("app.utils.hardware_detect.platform.machine", return_value="arm64")
    @patch("app.utils.hardware_detect.platform.system", return_value="Darwin")
    def test_sysctl_returns_chip_name(
        self, mock_sys, mock_machine, mock_which, mock_run
    ):
        mock_run.return_value = MagicMock(stdout="Apple M2 Pro\n")
        assert detect_apple_silicon() == "Apple M2 Pro"

    @patch("app.utils.hardware_detect.platform.processor", return_value="arm")
    @patch("app.utils.hardware_detect.subprocess.run", side_effect=OSError)
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/sbin/sysctl")
    @patch("app.utils.hardware_detect.platform.machine", return_value="arm64")
    @patch("app.utils.hardware_detect.platform.system", return_value="Darwin")
    def test_sysctl_fails_falls_back_to_processor(
        self, mock_sys, mock_machine, mock_which, mock_run, mock_proc
    ):
        assert detect_apple_silicon() == "arm"

    @patch("app.utils.hardware_detect.platform.processor", return_value="")
    @patch("app.utils.hardware_detect.shutil.which", return_value=None)
    @patch("app.utils.hardware_detect.platform.machine", return_value="arm64")
    @patch("app.utils.hardware_detect.platform.system", return_value="Darwin")
    def test_no_sysctl_no_processor_returns_fallback(
        self, mock_sys, mock_machine, mock_which, mock_proc
    ):
        assert detect_apple_silicon() == "Apple Silicon"

    @patch("app.utils.hardware_detect.subprocess.run")
    @patch("app.utils.hardware_detect.shutil.which", return_value="/usr/sbin/sysctl")
    @patch("app.utils.hardware_detect.platform.machine", return_value="arm64")
    @patch("app.utils.hardware_detect.platform.system", return_value="Darwin")
    def test_sysctl_empty_stdout_falls_back(
        self, mock_sys, mock_machine, mock_which, mock_run
    ):
        mock_run.return_value = MagicMock(stdout="   \n")
        # sysctl returned blank → falls through to platform.processor()
        with patch("app.utils.hardware_detect.platform.processor", return_value="arm"):
            assert detect_apple_silicon() == "arm"


# ---------------------------------------------------------------------------
# detect_apple_silicon_tier
# ---------------------------------------------------------------------------


class TestDetectAppleSiliconTier:
    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value=None)
    def test_not_apple_silicon_returns_none(self, mock_detect):
        assert detect_apple_silicon_tier() is None

    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M1")
    def test_base_m1_is_small(self, mock_detect):
        assert detect_apple_silicon_tier() == "small"

    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M2")
    def test_base_m2_is_small(self, mock_detect):
        assert detect_apple_silicon_tier() == "small"

    @patch(
        "app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M1 Pro"
    )
    def test_m1_pro_is_medium(self, mock_detect):
        assert detect_apple_silicon_tier() == "medium"

    @patch(
        "app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M2 Max"
    )
    def test_m2_max_is_medium(self, mock_detect):
        assert detect_apple_silicon_tier() == "medium"

    @patch(
        "app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M2 Ultra"
    )
    def test_m2_ultra_is_medium(self, mock_detect):
        assert detect_apple_silicon_tier() == "medium"

    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M3")
    def test_m3_is_medium(self, mock_detect):
        assert detect_apple_silicon_tier() == "medium"

    @patch(
        "app.utils.hardware_detect.detect_apple_silicon", return_value="Apple M4 Pro"
    )
    def test_m4_pro_is_medium(self, mock_detect):
        assert detect_apple_silicon_tier() == "medium"


# ---------------------------------------------------------------------------
# detect_hardware_tier
# ---------------------------------------------------------------------------


class TestDetectHardwareTier:
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value="small")
    def test_apple_silicon_path(self, mock_tier):
        assert detect_hardware_tier() == "small"

    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=["RTX 3080"])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value=None)
    def test_gpu_present_returns_medium(self, mock_apple, mock_mem, mock_gpu):
        mock_mem.return_value = MagicMock(total=4 * 1024**3)
        assert detect_hardware_tier() == "medium"

    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=[])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value=None)
    def test_high_ram_no_gpu_returns_medium(self, mock_apple, mock_mem, mock_gpu):
        mock_mem.return_value = MagicMock(total=16 * 1024**3)
        assert detect_hardware_tier() == "medium"

    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=[])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value=None)
    def test_mid_ram_no_gpu_returns_small(self, mock_apple, mock_mem, mock_gpu):
        mock_mem.return_value = MagicMock(total=6 * 1024**3)
        assert detect_hardware_tier() == "small"

    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=[])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value=None)
    def test_low_ram_no_gpu_returns_nano(self, mock_apple, mock_mem, mock_gpu):
        mock_mem.return_value = MagicMock(total=2 * 1024**3)
        assert detect_hardware_tier() == "nano"

    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=[])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value=None)
    def test_exactly_8gb_returns_medium(self, mock_apple, mock_mem, mock_gpu):
        mock_mem.return_value = MagicMock(total=8 * 1024**3)
        assert detect_hardware_tier() == "medium"

    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=[])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    @patch("app.utils.hardware_detect.detect_apple_silicon_tier", return_value=None)
    def test_exactly_4gb_returns_small(self, mock_apple, mock_mem, mock_gpu):
        mock_mem.return_value = MagicMock(total=4 * 1024**3)
        assert detect_hardware_tier() == "small"


# ---------------------------------------------------------------------------
# get_hardware_info
# ---------------------------------------------------------------------------


class TestGetHardwareInfo:
    @patch(
        "app.utils.hardware_detect.ort.get_available_providers",
        return_value=["CPUExecutionProvider"],
    )
    @patch("app.utils.hardware_detect.detect_hardware_tier", return_value="medium")
    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value=None)
    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=["RTX 3080"])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    def test_dict_has_all_keys(
        self, mock_mem, mock_gpu, mock_apple, mock_tier, mock_ort
    ):
        mock_mem.return_value = MagicMock(total=16 * 1024**3)
        info = get_hardware_info()
        assert set(info.keys()) == {
            "ram_gb",
            "gpu_detected",
            "gpu_names",
            "apple_silicon",
            "available_providers",
            "recommended_tier",
        }

    @patch(
        "app.utils.hardware_detect.ort.get_available_providers",
        return_value=["CPUExecutionProvider"],
    )
    @patch("app.utils.hardware_detect.detect_hardware_tier", return_value="medium")
    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value=None)
    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=["RTX 3080"])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    def test_values_match_mocks(
        self, mock_mem, mock_gpu, mock_apple, mock_tier, mock_ort
    ):
        mock_mem.return_value = MagicMock(total=16 * 1024**3)
        info = get_hardware_info()
        assert info["ram_gb"] == 16.0
        assert info["gpu_detected"] is True
        assert info["gpu_names"] == ["RTX 3080"]
        assert info["apple_silicon"] is None
        assert info["available_providers"] == ["CPUExecutionProvider"]
        assert info["recommended_tier"] == "medium"

    @patch(
        "app.utils.hardware_detect.ort.get_available_providers",
        return_value=["CPUExecutionProvider"],
    )
    @patch("app.utils.hardware_detect.detect_hardware_tier", return_value="nano")
    @patch("app.utils.hardware_detect.detect_apple_silicon", return_value=None)
    @patch("app.utils.hardware_detect.detect_physical_gpu", return_value=[])
    @patch("app.utils.hardware_detect.psutil.virtual_memory")
    def test_no_gpu_detected_false(
        self, mock_mem, mock_gpu, mock_apple, mock_tier, mock_ort
    ):
        mock_mem.return_value = MagicMock(total=2 * 1024**3)
        info = get_hardware_info()
        assert info["gpu_detected"] is False
        assert info["gpu_names"] == []
