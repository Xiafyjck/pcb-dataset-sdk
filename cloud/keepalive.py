"""Project-authorized GPU keepalive, owned and terminated by the job supervisor."""
import argparse
import concurrent.futures
import signal
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--period", type=float, default=3600)
    parser.add_argument("--duration", type=float, default=300)
    parser.add_argument("--duty", type=float, default=0.5)
    args = parser.parse_args()
    if not (0 < args.duty <= 1 and 0 < args.duration <= args.period):
        parser.error("Expected 0 < duty <= 1 and 0 < duration <= period")
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError("GPU keepalive requires a working CUDA runtime")
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    torch.set_num_threads(1)
    def worker(index):
        with torch.cuda.device(index):
            a = torch.randn((2048, 2048), device=f"cuda:{index}", dtype=torch.float16)
            out = torch.empty_like(a)
            while running:
                cycle = time.monotonic()
                if index == 0:
                    print("GPU keepalive pulse started", flush=True)
                while running and time.monotonic() - cycle < args.duration:
                    frame = time.monotonic()
                    while running and time.monotonic() - frame < 0.1 * args.duty:
                        torch.mm(a, a, out=out)
                        torch.cuda.synchronize(index)
                    time.sleep(max(0, 0.1 - (time.monotonic() - frame)))
                if index == 0:
                    print("GPU keepalive pulse completed", flush=True)
                while running and time.monotonic() - cycle < args.period:
                    time.sleep(min(1, max(0, args.period - (time.monotonic() - cycle))))

    with concurrent.futures.ThreadPoolExecutor(max_workers=torch.cuda.device_count()) as pool:
        futures = [pool.submit(worker, index) for index in range(torch.cuda.device_count())]
        while running:
            for future in futures:
                if future.done():
                    running = False
                    future.result()
            time.sleep(0.2)


if __name__ == "__main__":
    main()
