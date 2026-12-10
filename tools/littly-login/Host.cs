using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

internal static class Host
{
    private const string Origin = "chrome-extension://caaffcmkejpgbcfeblbjnhghlpfcbiie/";
    private const string Prefix = "Hotpost/Littly/";
    private const uint Generic = 1;
    private const uint PersistOnThisComputer = 2;
    private const int NotFound = 1168;
    // Not under AppData: packaged (MSIX) agent apps such as Claude/Codex get AppData writes
    // redirected to their private package folder, which Chrome's host launch cannot see.
    private static readonly string DirectoryPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
        "Hotpost", "LittlyLogin");
    private static readonly string QueuePath = Path.Combine(DirectoryPath, "pending.json");
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

    private static void RecordHostStatus(string status)
    {
        try
        {
            Directory.CreateDirectory(DirectoryPath);
            File.WriteAllText(Path.Combine(DirectoryPath, "host-status.txt"),
                DateTime.UtcNow.ToString("o") + " " + status);
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct Credential
    {
        public uint Flags;
        public uint Type;
        public string TargetName;
        public string Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public uint BlobSize;
        public IntPtr Blob;
        public uint Persist;
        public uint AttributeCount;
        public IntPtr Attributes;
        public string TargetAlias;
        public string UserName;
    }

    [DllImport("Advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CredWrite(ref Credential credential, uint flags);
    [DllImport("Advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CredRead(string target, uint type, uint flags, out IntPtr credential);
    [DllImport("Advapi32.dll")]
    private static extern void CredFree(IntPtr credential);

    private sealed class Request
    {
        public string account { get; set; }
        public long expiresUtcTicks { get; set; }
    }

    private static bool ValidAccount(string account)
    {
        return account != null && Regex.IsMatch(account, @"\A[a-z0-9_][a-z0-9_.]{0,29}\z");
    }

    private static SecureString ReadPassword()
    {
        var password = new SecureString();
        if (Console.IsInputRedirected)
        {
            // Read a private pipe without putting the password in the argument list.
            for (int ch = Console.Read(); ch >= 0 && ch != '\n' && ch != '\r'; ch = Console.Read())
            {
                if (password.Length == 1280) throw new InvalidDataException();
                password.AppendChar((char)ch);
            }
        }
        else
        {
            Console.Error.Write("Littly password: ");
            while (true)
            {
                ConsoleKeyInfo key = Console.ReadKey(true);
                if (key.Key == ConsoleKey.Enter) break;
                if (key.Key == ConsoleKey.Backspace && password.Length > 0)
                    password.RemoveAt(password.Length - 1);
                else if (!char.IsControl(key.KeyChar) && password.Length < 1280)
                    password.AppendChar(key.KeyChar);
            }
            Console.Error.WriteLine();
        }
        return password;
    }

    private static void Register(string account, string username)
    {
        if (!Regex.IsMatch(username, @"\A[^\s@]+@[^\s@]+\.[^\s@]+\z") || username.Length > 254)
            throw new InvalidDataException();
        using (SecureString password = ReadPassword())
        {
            if (password.Length == 0) throw new InvalidDataException();
            IntPtr secret = Marshal.SecureStringToGlobalAllocUnicode(password);
            try
            {
                var credential = new Credential {
                    Type = Generic, TargetName = Prefix + account, UserName = username,
                    Blob = secret, BlobSize = (uint)(password.Length * 2),
                    Persist = PersistOnThisComputer
                };
                if (!CredWrite(ref credential, 0))
                    throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            }
            finally { Marshal.ZeroFreeGlobalAllocUnicode(secret); }
        }
    }

    private static IntPtr OpenCredential(string account)
    {
        IntPtr pointer;
        if (CredRead(Prefix + account, Generic, 0, out pointer)) return pointer;
        int error = Marshal.GetLastWin32Error();
        if (error == NotFound) return IntPtr.Zero;
        throw new System.ComponentModel.Win32Exception(error);
    }

    private static T WithQueue<T>(Func<T> action)
    {
        using (var mutex = new Mutex(false, @"Local\Hotpost.LittlyLogin.Queue"))
        {
            try
            {
                if (!mutex.WaitOne(TimeSpan.FromSeconds(3))) throw new TimeoutException();
            }
            catch (AbandonedMutexException) { }
            try { return action(); }
            finally { mutex.ReleaseMutex(); }
        }
    }

    private static Request Pending()
    {
        if (!File.Exists(QueuePath)) return null;
        Request request = Json.Deserialize<Request>(File.ReadAllText(QueuePath));
        if (request == null || !ValidAccount(request.account)) throw new InvalidDataException();
        if (request.expiresUtcTicks > DateTime.UtcNow.Ticks) return request;
        File.Delete(QueuePath);
        return null;
    }

    private static object Take()
    {
        Request request = WithQueue(() =>
        {
            Request pending = Pending();
            if (pending != null) File.Delete(QueuePath);
            return pending;
        });
        if (request == null) return new { status = "idle" };

        IntPtr pointer = OpenCredential(request.account);
        if (pointer == IntPtr.Zero) return new { status = "missing" };
        try
        {
            var credential = (Credential)Marshal.PtrToStructure(pointer, typeof(Credential));
            if (credential.BlobSize == 0 || credential.BlobSize > 2560 || credential.BlobSize % 2 != 0)
                return new { status = "invalid" };
            return new {
                status = "ready",
                username = credential.UserName,
                password = Marshal.PtrToStringUni(credential.Blob, (int)(credential.BlobSize / 2))
            };
        }
        finally { CredFree(pointer); }
    }

    private static void RunBrowserHost()
    {
        using (var reader = new BinaryReader(Console.OpenStandardInput()))
        using (var writer = new BinaryWriter(Console.OpenStandardOutput()))
        {
            object result;
            try
            {
                int length = reader.ReadInt32();
                if (length <= 0 || length > 128) throw new InvalidDataException();
                byte[] bytes = reader.ReadBytes(length);
                if (bytes.Length != length) throw new EndOfStreamException();
                var message = Json.Deserialize<System.Collections.Generic.Dictionary<string, string>>(
                    Encoding.UTF8.GetString(bytes));
                if (message.Count != 1 || !message.ContainsKey("action") || message["action"] != "take")
                    throw new InvalidDataException();
                result = Take();
            }
            catch { result = new { status = "error" }; }
            byte[] response = Encoding.UTF8.GetBytes(Json.Serialize(result));
            writer.Write(response.Length);
            writer.Write(response);
            writer.Flush();
            Array.Clear(response, 0, response.Length);
        }
    }

    private static int Main(string[] args)
    {
        try
        {
            if (args.Length > 0 && args[0].StartsWith("chrome-extension://", StringComparison.Ordinal))
            {
                if (args[0] != Origin || args.Length > 2 ||
                    (args.Length == 2 && !args[1].StartsWith("--parent-window=", StringComparison.Ordinal)))
                {
                    RecordHostStatus("rejected_browser_arguments");
                    return 2;
                }
                RecordHostStatus("connected");
                RunBrowserHost();
                RecordHostStatus("replied");
                return 0;
            }
            if (args.Length >= 2 && ValidAccount(args[1]))
            {
                string account = args[1];
                if (args.Length == 3 && args[0] == "register")
                {
                    Register(account, args[2]);
                    Console.WriteLine("registered " + account);
                    return 0;
                }
                if (args.Length == 2 && (args[0] == "status" || args[0] == "queue"))
                {
                    IntPtr pointer = OpenCredential(account);
                    if (pointer == IntPtr.Zero)
                    {
                        Console.WriteLine("missing " + account);
                        return 3;
                    }
                    CredFree(pointer);
                    if (args[0] == "status")
                    {
                        Console.WriteLine("registered " + account);
                        return 0;
                    }
                    bool queued = WithQueue(() =>
                    {
                        if (Pending() != null) return false;
                        Directory.CreateDirectory(DirectoryPath);
                        var request = new Request { account = account,
                            expiresUtcTicks = DateTime.UtcNow.AddSeconds(45).Ticks };
                        File.WriteAllText(QueuePath, Json.Serialize(request));
                        return true;
                    });
                    Console.WriteLine(queued ? "queued " + account : "a login is already queued");
                    return queued ? 0 : 4;
                }
            }
            Console.Error.WriteLine("Use: register ACCOUNT EMAIL | status ACCOUNT | queue ACCOUNT");
            return 2;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Littly helper failed: " + error.GetType().Name);
            return 1;
        }
    }
}
