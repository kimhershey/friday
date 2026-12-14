/*
 * @file Launcher.cs
 * @description 설치 파일로 설치한 프라이데이의 실행 파일(Friday.exe)과 명령줄 도구(friday-cli.exe)입니다.
 * @module deploy/windows/launcher/Launcher
 *
 * 설치 폴더의 모양:
 *   Friday.exe, friday-cli.exe
 *   app\        프라이데이의 코드(저장소 루트와 같은 모양)
 *   runtime\    함께 설치된 Python, Node.js, PostgreSQL, llama-server
 *
 * Friday.exe가 하는 일:
 *   1) 데이터 폴더(%LOCALAPPDATA%\Friday), 런타임 폴더, 자기 위치를 환경변수로 알려 줍니다.
 *   2) 뜨기 전의 준비(설정 파일, 내장 DB, 테이블)를 합니다: python -m deploy prepare
 *   3) 작업 실행기를 띄우고 끝날 때까지 기다립니다: python -m scheduler
 * 콘솔 창은 띄우지 않습니다. 이미 떠 있으면 또 띄우지 않습니다.
 *
 * friday-cli.exe는 같은 환경변수를 넣고 Python 모듈 하나를 콘솔에서 돌립니다(복원, 설치 뒤 점검 등).
 *   friday-cli.exe shared.backup.restore <백업 파일>
 *
 * Windows에 들어 있는 .NET Framework 4의 컴파일러(csc.exe)로 빌드하므로 C# 5의 문법만 씁니다.
 */

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

[assembly: AssemblyTitle("FRIDAY")]
[assembly: AssemblyProduct("FRIDAY")]
[assembly: AssemblyDescription("FRIDAY AI assistant launcher")]

namespace Friday.Launcher
{
    /// <summary>사용자에게 보이는 문구. Windows의 표시 언어가 한국어면 한국어, 아니면 영어로 보입니다.</summary>
    internal static class Strings
    {
        private static readonly bool IsKorean =
            CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ko";

        public static string Title
        {
            get { return "FRIDAY"; }
        }

        public static string BrokenInstall
        {
            get
            {
                return IsKorean
                    ? "프라이데이의 설치가 온전하지 않습니다. 설치 파일로 다시 설치해 주세요.\n\n찾지 못한 파일: "
                    : "The FRIDAY installation is incomplete. Please run the installer again.\n\nMissing file: ";
            }
        }

        public static string PrepareFailed
        {
            get
            {
                return IsKorean
                    ? "프라이데이를 시작할 준비를 마치지 못했습니다.\n\n"
                    : "FRIDAY could not finish preparing to start.\n\n";
            }
        }

        public static string StartFailed
        {
            get
            {
                return IsKorean
                    ? "프라이데이가 시작하지 못하고 끝났습니다."
                    : "FRIDAY stopped before it could start.";
            }
        }

        public static string LogHint
        {
            get { return IsKorean ? "\n\n자세한 내용은 로그 폴더를 확인하세요:\n" : "\n\nSee the log folder for details:\n"; }
        }

        public static string CliUsage
        {
            get
            {
                return IsKorean
                    ? "사용법: friday-cli <Python 모듈> [인자...]\n  예: friday-cli shared.backup.restore <백업 파일>\n      friday-cli deploy prepare"
                    : "usage: friday-cli <python module> [arguments...]\n  e.g. friday-cli shared.backup.restore <backup file>\n       friday-cli deploy prepare";
            }
        }
    }

    /// <summary>설치 폴더와 데이터 폴더의 위치.</summary>
    internal sealed class Layout
    {
        public const string DataDirVariable = "FRIDAY_DATA_DIR";
        public const string RuntimeDirVariable = "FRIDAY_RUNTIME_DIR";
        public const string LauncherPathVariable = "FRIDAY_LAUNCHER_PATH";
        private const string GuiLauncherName = "Friday.exe";

        public readonly string InstallDir;
        public readonly string AppDir;
        public readonly string RuntimeDir;
        public readonly string PythonPath;
        public readonly string DataDir;
        public readonly string LogDir;
        public readonly string LauncherPath;

        private Layout(string installDir, string dataDir)
        {
            InstallDir = installDir;
            AppDir = Path.Combine(installDir, "app");
            RuntimeDir = Path.Combine(installDir, "runtime");
            PythonPath = Path.Combine(RuntimeDir, "python", "python.exe");
            DataDir = dataDir;
            LogDir = Path.Combine(dataDir, "var", "logs");
            LauncherPath = Path.Combine(installDir, GuiLauncherName);
        }

        /// <summary>이 실행 파일이 놓인 폴더와 환경변수로 위치를 정합니다.</summary>
        public static Layout Resolve()
        {
            string installDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);

            // 데이터 폴더는 환경변수로 옮길 수 있습니다. 없으면 사용자 계정의 로컬 앱 데이터 아래입니다.
            string dataDir = Environment.GetEnvironmentVariable(DataDirVariable);
            if (string.IsNullOrWhiteSpace(dataDir))
            {
                string localAppData = Environment.GetFolderPath(
                    Environment.SpecialFolder.LocalApplicationData);
                dataDir = Path.Combine(localAppData, "Friday");
            }
            return new Layout(installDir, Path.GetFullPath(dataDir));
        }

        /// <summary>Python에 넘길 환경변수를 프로세스 시작 정보에 넣습니다.</summary>
        public void ApplyEnvironment(ProcessStartInfo startInfo)
        {
            startInfo.EnvironmentVariables[DataDirVariable] = DataDir;
            startInfo.EnvironmentVariables[RuntimeDirVariable] = RuntimeDir;
            startInfo.EnvironmentVariables[LauncherPathVariable] = LauncherPath;
            // 출력의 한글이 깨지지 않게 하고, 이 PC의 다른 Python 설정이 섞이지 않게 합니다.
            startInfo.EnvironmentVariables["PYTHONUTF8"] = "1";
            startInfo.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
            startInfo.EnvironmentVariables.Remove("PYTHONHOME");
            startInfo.EnvironmentVariables.Remove("PYTHONPATH");
        }

        /// <summary>설치 폴더에 꼭 있어야 하는 파일 가운데 없는 것을 찾습니다. 모두 있으면 null입니다.</summary>
        public string FindMissingFile()
        {
            if (!File.Exists(PythonPath))
            {
                return PythonPath;
            }
            string entry = Path.Combine(AppDir, "scheduler", "__main__.py");
            if (!File.Exists(entry))
            {
                return entry;
            }
            return null;
        }
    }

    /// <summary>Python 모듈을 띄우는 일을 맡습니다.</summary>
    internal static class PythonRunner
    {
        /// <summary>Windows의 규칙대로 인자 하나에 따옴표를 입힙니다.</summary>
        public static string Quote(string argument)
        {
            if (argument.Length > 0 && argument.IndexOfAny(new[] { ' ', '\t', '"' }) < 0)
            {
                return argument;
            }
            StringBuilder quoted = new StringBuilder("\"");
            int backslashes = 0;
            foreach (char character in argument)
            {
                if (character == '\\')
                {
                    backslashes++;
                    continue;
                }
                if (character == '"')
                {
                    // 따옴표 앞의 역슬래시는 두 배로 늘리고, 따옴표에는 역슬래시를 붙입니다.
                    quoted.Append('\\', backslashes * 2 + 1);
                }
                else
                {
                    quoted.Append('\\', backslashes);
                }
                quoted.Append(character);
                backslashes = 0;
            }
            // 닫는 따옴표 앞의 역슬래시도 두 배로 늘립니다.
            quoted.Append('\\', backslashes * 2);
            quoted.Append('"');
            return quoted.ToString();
        }

        private static ProcessStartInfo BuildStartInfo(Layout layout, IEnumerable<string> arguments)
        {
            List<string> parts = new List<string>();
            foreach (string argument in arguments)
            {
                parts.Add(Quote(argument));
            }
            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = layout.PythonPath;
            startInfo.Arguments = string.Join(" ", parts);
            startInfo.WorkingDirectory = layout.AppDir;
            startInfo.UseShellExecute = false;
            layout.ApplyEnvironment(startInfo);
            return startInfo;
        }

        /// <summary>창 없이 모듈을 돌리고, 출력을 모아 끝난 부호와 함께 돌려줍니다.</summary>
        public static int RunCaptured(Layout layout, IEnumerable<string> arguments, StringBuilder output)
        {
            ProcessStartInfo startInfo = BuildStartInfo(layout, arguments);
            startInfo.CreateNoWindow = true;
            startInfo.RedirectStandardOutput = true;
            startInfo.RedirectStandardError = true;
            startInfo.StandardOutputEncoding = Encoding.UTF8;
            startInfo.StandardErrorEncoding = Encoding.UTF8;

            using (Process process = new Process())
            {
                process.StartInfo = startInfo;
                DataReceivedEventHandler collect = delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data == null)
                    {
                        return;
                    }
                    lock (output)
                    {
                        output.AppendLine(e.Data);
                    }
                };
                process.OutputDataReceived += collect;
                process.ErrorDataReceived += collect;
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                return process.ExitCode;
            }
        }

        /// <summary>창 없이 모듈을 띄우고 끝날 때까지 기다립니다. 출력은 받지 않습니다(로그 파일에 남습니다).</summary>
        public static int RunHidden(Layout layout, IEnumerable<string> arguments)
        {
            ProcessStartInfo startInfo = BuildStartInfo(layout, arguments);
            // 창 없는 콘솔을 주면, 이 프로세스가 띄우는 Node.js와 추론 서버도 콘솔 창을 띄우지 않습니다.
            startInfo.CreateNoWindow = true;
            using (Process process = Process.Start(startInfo))
            {
                process.WaitForExit();
                return process.ExitCode;
            }
        }

        /// <summary>지금의 콘솔에서 모듈을 돌립니다.</summary>
        public static int RunInConsole(Layout layout, IEnumerable<string> arguments)
        {
            ProcessStartInfo startInfo = BuildStartInfo(layout, arguments);
            using (Process process = Process.Start(startInfo))
            {
                process.WaitForExit();
                return process.ExitCode;
            }
        }
    }

    internal static class Program
    {
        // 설치 파일(Inno Setup)이 같은 이름으로 프라이데이가 떠 있는지 봅니다.
        private const string MutexName = "FridayAssistantLauncher";
        private const string LauncherLogName = "launcher.log";
        private const int ExitFailed = 1;
        private const int ExitUsage = 2;
        // 이보다 빨리 오류로 끝나면 시작하지 못한 것으로 보고 알립니다.
        private static readonly TimeSpan QuickFailure = TimeSpan.FromSeconds(30);
        private const int TailLines = 12;

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBoxW(IntPtr owner, string text, string caption, uint type);

        private const uint MessageBoxError = 0x00000010;

        private static void ShowError(string text)
        {
            MessageBoxW(IntPtr.Zero, text, Strings.Title, MessageBoxError);
        }

        /// <summary>준비 단계의 출력을 실행 파일의 로그에 덧붙입니다. 비밀 값은 준비 단계가 출력하지 않습니다.</summary>
        private static void AppendLog(Layout layout, string text)
        {
            try
            {
                Directory.CreateDirectory(layout.LogDir);
                string stamp = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
                File.AppendAllText(
                    Path.Combine(layout.LogDir, LauncherLogName),
                    "[" + stamp + "]\r\n" + text + "\r\n",
                    new UTF8Encoding(false));
            }
            catch (IOException)
            {
                // 로그를 적지 못해도 시작은 이어 갑니다.
            }
            catch (UnauthorizedAccessException)
            {
            }
        }

        private static string Tail(string text, int lines)
        {
            string[] all = text.Replace("\r\n", "\n").TrimEnd('\n').Split('\n');
            int start = Math.Max(0, all.Length - lines);
            return string.Join("\n", all, start, all.Length - start);
        }

        /// <summary>Friday.exe: 준비한 뒤 작업 실행기를 띄우고 끝날 때까지 기다립니다.</summary>
        private static int RunAssistant(Layout layout)
        {
            bool isFirstInstance;
            using (Mutex mutex = new Mutex(true, MutexName, out isFirstInstance))
            {
                // 이미 떠 있으면 조용히 끝냅니다.
                if (!isFirstInstance)
                {
                    return 0;
                }

                // 1) 설치가 온전한지 봅니다.
                string missing = layout.FindMissingFile();
                if (missing != null)
                {
                    ShowError(Strings.BrokenInstall + missing);
                    return ExitFailed;
                }
                Directory.CreateDirectory(layout.DataDir);

                // 2) 뜨기 전의 준비: 설정 파일, 내장 DB, 테이블, 저장 폴더.
                StringBuilder output = new StringBuilder();
                int prepared = PythonRunner.RunCaptured(
                    layout, new[] { "-m", "deploy", "prepare" }, output);
                AppendLog(layout, output.ToString());
                if (prepared != 0)
                {
                    ShowError(
                        Strings.PrepareFailed + Tail(output.ToString(), TailLines)
                        + Strings.LogHint + layout.LogDir);
                    return ExitFailed;
                }

                // 3) 작업 실행기. 나머지 실행 단위는 작업 실행기가 띄웁니다.
                Stopwatch watch = Stopwatch.StartNew();
                int exitCode = PythonRunner.RunHidden(layout, new[] { "-m", "scheduler" });
                if (exitCode != 0 && watch.Elapsed < QuickFailure)
                {
                    ShowError(Strings.StartFailed + Strings.LogHint + layout.LogDir);
                }
                GC.KeepAlive(mutex);
                return exitCode;
            }
        }

        /// <summary>friday-cli.exe: 같은 환경에서 Python 모듈 하나를 콘솔에서 돌립니다.</summary>
        private static int RunModule(Layout layout, string[] args)
        {
            if (args.Length == 0)
            {
                Console.Error.WriteLine(Strings.CliUsage);
                return ExitUsage;
            }
            string missing = layout.FindMissingFile();
            if (missing != null)
            {
                Console.Error.WriteLine(Strings.BrokenInstall + missing);
                return ExitFailed;
            }
            Directory.CreateDirectory(layout.DataDir);

            List<string> arguments = new List<string>();
            arguments.Add("-m");
            arguments.AddRange(args);
            return PythonRunner.RunInConsole(layout, arguments);
        }

        [STAThread]
        private static int Main(string[] args)
        {
            Layout layout = Layout.Resolve();
#if CLI
            return RunModule(layout, args);
#else
            return RunAssistant(layout);
#endif
        }
    }
}
