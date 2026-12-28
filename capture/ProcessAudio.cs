// Windows 11 process loopback, called by rec.py. stdout is 48 kHz stereo s16le.
// The process-specific endpoint prevents microphone and unrelated desktop audio
// from being mixed in. We never fall back to an endpoint loopback.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

[ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IOperation {
    [PreserveSig] int GetActivateResult(out int hr,[MarshalAs(UnmanagedType.IUnknown)] out object instance);
}
[ComVisible(true), Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface ICompletion {
    [PreserveSig] int ActivateCompleted(IntPtr op);
}
[ComVisible(true), Guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAgileObject {}
[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
public class Activation : ICompletion, IAgileObject {
    public ManualResetEvent Ready = new ManualResetEvent(false);
    public int ActivateCompleted(IntPtr op) { Ready.Set(); return 0; }
}

[StructLayout(LayoutKind.Sequential,Pack=2)]
struct Format {
    public ushort tag, channels;
    public uint rate, bytesPerSec;
    public ushort align, bits, extra;
}
[StructLayout(LayoutKind.Explicit,Size=24)]
struct Variant {
    [FieldOffset(0)] public ushort type;
    [FieldOffset(8)] public int size;
    [FieldOffset(16)] public IntPtr data;
}
[ComImport, Guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioClient {
    void Initialize(int mode, uint flags, long duration, long period, ref Format format, IntPtr guid);
    void GetBufferSize(out uint size);
    void GetStreamLatency(out long latency);
    void GetCurrentPadding(out uint padding);
    void IsFormatSupported();
    void GetMixFormat();
    void GetDevicePeriod();
    void Start();
    void Stop();
    void Reset();
    void SetEventHandle(IntPtr handle);
    void GetService(ref Guid iid, [MarshalAs(UnmanagedType.IUnknown)] out object service);
}
[ComImport, Guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface ICapture {
    void GetBuffer(out IntPtr samples,out uint frames,out uint flags,out ulong position,out ulong qpc);
    void ReleaseBuffer(uint frames);
    void GetNextPacketSize(out uint frames);
}

class ProcessAudio {
    [DllImport("Mmdevapi.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern int ActivateAudioInterfaceAsync(string endpoint, ref Guid iid,
        ref Variant parameters, ICompletion completion, out IOperation operation);

    static IAudioClient Open(int pid) {
        Guid iid = typeof(IAudioClient).GUID;
        // VT_BLOB of AUDIOCLIENT_ACTIVATION_PARAMS { PROCESS_LOOPBACK, pid, INCLUDE_TREE }
        Variant v = new Variant {type=65, size=12, data=Marshal.AllocHGlobal(12)};
        try {
            Marshal.Copy(new int[]{1,pid,0},0,v.data,3);
            Activation completion = new Activation();
            IOperation op;
            Marshal.ThrowExceptionForHR(ActivateAudioInterfaceAsync(
                @"VAD\Process_Loopback",ref iid,ref v,completion,out op));
            if (!completion.Ready.WaitOne(8000)) throw new TimeoutException("Audio activation");
            int hr;
            object instance;
            Marshal.ThrowExceptionForHR(op.GetActivateResult(out hr,out instance));
            Marshal.ThrowExceptionForHR(hr);
            return (IAudioClient)instance;
        } finally { Marshal.FreeHGlobal(v.data); }
    }
    static long Now() { return (long)(Stopwatch.GetTimestamp() * (10000000.0 / Stopwatch.Frequency)); }
    static long Frames(long ticks) { return (long)Math.Round(ticks * 0.0048); }
    static long limit = long.MaxValue;
    static long written;
    static byte[] zeros = new byte[19200];
    static void Fill(Stream stream,long until) {
        while (written < until) {
            int size=(int)Math.Min(until-written,zeros.Length/4);
            stream.Write(zeros,0,size*4);
            written+=size;
        }
    }

    [MTAThread]
    static int Main(string[] args) {
        try {
            int pid = int.Parse(args[0]);
            long epoch=long.Parse(args[1]);
            long duration=long.Parse(args[2]);
            if (duration>0) limit=duration*48000;
            var watch=Process.GetProcessById(pid);
            var client=Open(pid);
            var fmt=new Format { tag=1,channels=2,rate=48000,bytesPerSec=192000,align=4,bits=16 };
            client.Initialize(0,0x80020000u,2000000,0,ref fmt,IntPtr.Zero);
            object service;
            var guid=typeof(ICapture).GUID;
            client.GetService(ref guid,out service);
            ICapture cap=(ICapture)service;
            client.Start();
            var stopper=new Thread(delegate() {
                string msg=Console.ReadLine();
                long end;
                if (!long.TryParse(msg,out end)) end=Now();
                Interlocked.Exchange(ref limit,Math.Min(limit,Math.Max(0,Frames(end-epoch))));
            });
            stopper.IsBackground=true;
            stopper.Start();
            byte[] buffer=new byte[192000];
            long packets=0;
            Console.Error.WriteLine("ready");
            using (var output=Console.OpenStandardOutput()) {
                while (written<Interlocked.Read(ref limit)) {
                    uint frames;
                    cap.GetNextPacketSize(out frames);
                    if (frames==0) {
                        // Keep a safety margin for not-yet-delivered packets while the game is silent.
                        Fill(output,Math.Min(limit,Frames(Now()-epoch)-12000));
                        if (watch.HasExited) break;
                        Thread.Sleep(4);
                        continue;
                    }
                    IntPtr samples;
                    uint flags;
                    ulong pos,qpc;
                    cap.GetBuffer(out samples,out frames,out flags,out pos,out qpc);
                    try {
                        long first=Frames((long)qpc-epoch);
                        if ((flags&4)!=0 || Math.Abs((long)qpc-Now())>10000000)
                            first=written>0?written:Frames(Now()-epoch)-frames;
                        if (written>0 && Math.Abs(first-written)<24) first=written;
                        Fill(output,Math.Min(limit,first));
                        int skip=(int)Math.Min(frames,Math.Max(0,written-first));
                        int n=(int)Math.Min(frames-skip,Math.Max(0,limit-written));
                        if(n>0) {
                            if ((flags&2)!=0) Fill(output,written+n);
                            else {
                                if(buffer.Length<n*4) buffer=new byte[n*4];
                                Marshal.Copy(IntPtr.Add(samples,skip*4),buffer,0,n*4);
                                output.Write(buffer,0,n*4);
                                written+=n;
                                packets++;
                            }
                        }
                    } finally { cap.ReleaseBuffer(frames); }
                }
            }
            client.Stop();
            Console.Error.WriteLine("packets={0} frames={1}",packets,written);
            return 0;
        } catch(Exception e) {
            Console.Error.WriteLine("Process loopback failed: {0} (0x{1:X8})",e.Message,e.HResult);
            return 1;
        }
    }
}
