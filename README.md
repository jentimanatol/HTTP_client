# Programming Assignment 1 · Programming with Sockets

**Anatolie Jentimir**  
COMP.5630 Data Communications I · UMass Lowell

## Run on Windows

Extract this ZIP. The client and server use Python 3.10 or later and the standard library.

1. Double-click `start_server.bat` and leave that window open.
2. Double-click `start_client.bat`. It requests `index.html` and pauses so you can read the response.
3. Press **Ctrl+C** in the server window when finished.

The PowerShell commands below provide the same startup plus the additional GET and PUT demonstrations.

**Window 1**

```powershell
py -3 myserver.py 5678 --root www
```

**Window 2**

```powershell
py -3 myclient.py 127.0.0.1 5678 GET index.html
py -3 myclient.py 127.0.0.1 5678 GET missing.html
py -3 myclient.py 127.0.0.1 5678 PUT samples/upload.txt
Get-FileHash samples/upload.txt
Get-FileHash www/upload.txt
py -3 myclient.py gaia.cs.umass.edu 80 GET /wireshark-labs/HTTP-wireshark-file1.html
```

Open [the local demo page](http://127.0.0.1:5678/index.html) in a browser. It
should display **Socket server works**. The server keeps running until you
press **Ctrl+C**. To demonstrate the threaded mode, restart the server with
`py -3 myserver.py 5678 --root www --concurrent`.

On macOS or Linux, replace `py -3` with `python3`. Compare the uploaded and
original files with `cmp samples/upload.txt www/upload.txt`.

## Repeat the tests

```powershell
py -3 run_tests.py
py -3 run_tests.py --internet
```

The runner creates a temporary document root and chooses its own ports.
If you want the automated browser check, install Playwright and its Chromium,
then use `py -3 run_tests.py --browser`. You can also pass a compatible browser
executable with `--browser-executable`.

The optional `--use-env-proxy` flag uses the environment's HTTP proxy for the
public test. The client accepts an explicit proxy URL with `--http-proxy`.

## Submission files

- `myclient.py` and `myserver.py` contain the commented implementation.
- `start_server.bat` and `start_client.bat` launch the Windows demo.
- `Program_Design.pdf` describes the protocol, design choices, and extensions.
- `Test_Cases.pdf` describes the test cases, results, and limitations, and includes the Windows PowerShell screenshots.
- `execution_trace.txt` contains the recorded Linux test run and the Windows PowerShell results.
- `run_tests.py`, `www/index.html`, and `samples/upload.txt` reproduce the demo.
