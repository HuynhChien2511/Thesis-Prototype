"""
Điểm khởi chạy chính (Entry Point) của Prototype Trợ lý AI Hành chính công.
Tích hợp trọn gói 4 Sprint:
  - Sprint 1: Não bộ tri thức (RAG + ChromaDB + Gemini LLM)
  - Sprint 2: Đôi tai thính nhạy (Microphone + Faster-Whisper GPU)
  - Sprint 3: Khuôn miệng phát thanh (Text Normalizer + Edge-TTS)
  - Sprint 4: Trái tim điều phối (Pipeline toàn trình End-to-End)
"""
import io
import sys
import time
import argparse
from pathlib import Path

# Thêm thư mục prototype vào sys.path để import thuận tiện
CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.append(str(CURRENT_DIR))

# Đảm bảo in tiếng Việt chuẩn trên terminal Windows
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass

from src.config import (
    LLM_PROVIDER,
    GEMINI_MODEL,
    WHISPER_MODEL,
    WHISPER_DEVICE,
    TTS_VOICE,
    SIMILARITY_THRESHOLD,
    VISION_ENABLED,
    DATA_DIR,
    VECTOR_DB_DIR,
    ROS_BRIDGE_PORT,
    SESSION_DB_PATH,
)
from src.pipeline import VoiceAgentPipeline


BANNER = """
================================================================================
      HỆ THỐNG TRỢ LÝ AI TƯ VẤN DỊCH VỤ HÀNH CHÍNH CÔNG VIỆT NAM
              (Đề tài tốt nghiệp: AI Robot tương tác giọng nói)
================================================================================
  🧠 Mô hình LLM          : {llm_provider} ({gemini_model})
  🎧 Nhận diện tiếng nói  : Faster-Whisper ({whisper_model}) trên [{whisper_device}]
  🗣️  Tổng hợp giọng nói   : Edge-TTS ({tts_voice})
  👁️  Mắt thần thị giác   : YOLOv8n (HRI Proactive Greeting & Multimodal VQA)
  📚 Cơ sở dữ liệu RAG    : ChromaDB ({vector_dir})
  🌉 Cầu nối Robot ROS 2  : Localhost IPC Bridge (Port {ros_port})
  🛡️  Ngưỡng chống ảo giác: {threshold} (Nghiêm ngặt trích dẫn Điều/Khoản)
================================================================================
""".format(
    llm_provider=LLM_PROVIDER.upper(),
    gemini_model=GEMINI_MODEL,
    whisper_model=WHISPER_MODEL,
    whisper_device=WHISPER_DEVICE.upper(),
    tts_voice=TTS_VOICE,
    vector_dir=VECTOR_DB_DIR.name,
    ros_port=ROS_BRIDGE_PORT,
    threshold=SIMILARITY_THRESHOLD
)


def run_automated_demo(pipeline: VoiceAgentPipeline):
    """Chạy kịch bản tự động một câu hỏi mẫu để chứng minh luồng hoạt động."""
    sample_question = "Làm thẻ căn cước cho trẻ dưới 14 tuổi thì cần làm những gì?"
    print("\n" + "=" * 70)
    print(" [DEMO TỰ ĐỘNG]: THỬ NGHIỆM TRUY VẤN VĂN BẢN VÀ PHÁT RA LOA ")
    print(f"[*] Câu hỏi mẫu: \"{sample_question}\"")
    print("=" * 70)
    
    res = pipeline.process_text(sample_question, speak=pipeline.tts_enabled, streaming_tts=True)
    pipeline.print_latency_summary(res["latency"])
    print("\n[SUCCESS] Hoàn thành lượt chạy Demo tự động!")


def run_receptionist_mode(pipeline: VoiceAgentPipeline):
    """Chế độ Lễ tân tự động: Đứng quan sát, phát hiện người đến gần để chào đón."""
    if not pipeline.vision_enabled or pipeline.vision_mgr is None:
        print("\n[⚠️ CẢNH BÁO]: Chế độ Lễ tân cần bật Thị giác Camera (VISION_ENABLED=true và không truyền --no-vision).")
        return
    print("\n" + "=" * 70)
    print(" BẮT ĐẦU CHẾ ĐỘ LỄ TÂN ĐÓN TIẾP (PROACTIVE RECEPTIONIST) ")
    print("  • Camera đang quan sát người tiến lại gần để chào hỏi.")
    print("  • Nhấn [Ctrl + C] hoặc [Enter] để quay về Menu chính.")
    print("=" * 70)
    pipeline.resume_proactive_greeting()
    try:
        input("\n[👀 ĐANG QUAN SÁT...] Nhấn [Enter] bất kỳ lúc nào để DỪNG: ")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        pipeline.pause_proactive_greeting()
        print("\n[+] Đã dừng chế độ Lễ tân và quay về Menu chính.")


def print_menu():
    """Hiển thị menu lựa chọn phương thức tương tác."""
    print("\n" + "-" * 50)
    print("  XIN MỜI CHỌN CHẾ ĐỘ HOẠT ĐỘNG:")
    print("  [1] Tương tác giọng nói: Push-to-Talk (Mặc định - Nhấn Enter để nói)")
    print("  [2] Tương tác giọng nói: VAD (Tự động nhận diện khi cất lời)")
    print("  [3] Chế độ gõ phím: Nhập câu hỏi từ bàn phím (Dự phòng khi ồn)")
    print("  [4] Chạy Demo tự động (Kiểm tra nhanh 1 câu hỏi mẫu)")
    print("  [5] Chế độ Lễ tân tự động (Quan sát & chủ động chào đón khách)")
    print("  [6] Chế độ Nhà phát triển: Developer Telemetry HUD (GUI OpenCV)")
    print("  [0] Thoát hệ thống")
    print("-" * 50)


def main():
    parser = argparse.ArgumentParser(description="Prototype Trợ lý AI Robot Hành chính công")
    parser.add_argument(
        "--mode",
        choices=["ptt", "vad", "text", "auto", "receptionist", "dev"],
        help="Chế độ khởi chạy trực tiếp: ptt, vad, text, auto, receptionist, dev"
    )
    parser.add_argument(
        "--no-tts",
        action="store_true",
        help="Tắt âm thanh phát ra loa (chỉ in câu trả lời dạng văn bản)"
    )
    parser.add_argument(
        "--no-vision",
        action="store_true",
        help="Tắt module camera thị giác"
    )
    ros_group = parser.add_mutually_exclusive_group()
    ros_group.add_argument(
        "--ros-server",
        action="store_true",
        help="Tự động khởi chạy cầu nối ROS 2 IPC Bridge Server trong tiến trình này"
    )
    ros_group.add_argument(
        "--no-ros",
        action="store_true",
        help="Tắt định tuyến khẩu lệnh điều khiển Robot ROS 2"
    )
    args = parser.parse_args()

    print(BANNER)
    
    tts_enabled = not args.no_tts
    vision_enabled = False if args.no_vision else None
    ros_enabled = False if args.no_ros else None

    if args.mode == "dev":
        from dev_mode import run_dev_dashboard
        run_dev_dashboard(
            tts_enabled=tts_enabled,
            vision_enabled=vision_enabled,
            ros_enabled=ros_enabled,
            auto_start_bridge=True if args.ros_server else None,
        )
        return

    # Khởi tạo Pipeline tích hợp toàn trình (bật lưu phiên SQLite bền vững)
    pipeline = VoiceAgentPipeline(
        record_mode="ptt",
        tts_enabled=tts_enabled,
        vision_enabled=vision_enabled,
        ros_enabled=ros_enabled,
        auto_start_bridge=True if args.ros_server else None,
        session_db_path=SESSION_DB_PATH,
    )
    # Tạm dừng chào hỏi chủ động khi ở màn hình Menu để tránh spam console
    pipeline.pause_proactive_greeting()

    try:
        # Nếu người dùng truyền tham số trực tiếp qua dòng lệnh
        if args.mode:
            if args.mode == "ptt":
                pipeline.run_interactive_voice(mode="ptt")
            elif args.mode == "vad":
                pipeline.run_interactive_voice(mode="vad")
            elif args.mode == "text":
                pipeline.run_interactive_text()
            elif args.mode == "auto":
                run_automated_demo(pipeline)
            elif args.mode == "receptionist":
                run_receptionist_mode(pipeline)
            return

        # Nếu không có tham số, hiển thị Menu tương tác thân thiện
        while True:
            print_menu()
            try:
                choice = input("👉 Nhập lựa chọn của bạn (0-6): ").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n[+] Đã nhận tín hiệu dừng từ người dùng.")
                break

            try:
                if choice == "1":
                    pipeline.run_interactive_voice(mode="ptt")
                elif choice == "2":
                    pipeline.run_interactive_voice(mode="vad")
                elif choice == "3":
                    pipeline.run_interactive_text()
                elif choice == "4":
                    run_automated_demo(pipeline)
                elif choice == "5":
                    run_receptionist_mode(pipeline)
                elif choice == "6":
                    pipeline.cleanup()
                    pipeline = None
                    time.sleep(0.25)
                    from dev_mode import run_dev_dashboard
                    run_dev_dashboard(
                        tts_enabled=tts_enabled,
                        vision_enabled=vision_enabled,
                        ros_enabled=ros_enabled,
                        auto_start_bridge=True if args.ros_server else None,
                    )
                    return
                elif choice in ["0", "q", "exit", "quit"]:
                    print("\n[+] Đã thoát hệ thống. Cảm ơn bạn!")
                    break
                else:
                    print("[!] Lựa chọn không hợp lệ. Vui lòng nhập từ 0 đến 6.")
            except Exception as exc:
                print(f"[❌ LỖI THỰC THI CHẾ ĐỘ]: {exc}")
                if pipeline is None:
                    break

    except (KeyboardInterrupt, EOFError):
        print("\n[+] Đóng ứng dụng an toàn.")
    finally:
        if pipeline is not None:
            pipeline.cleanup()


if __name__ == "__main__":
    main()
