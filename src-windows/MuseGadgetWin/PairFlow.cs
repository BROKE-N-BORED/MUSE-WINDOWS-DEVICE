using MuseGadget.Core;

namespace MuseGadgetWin;

/// <summary>Pairing orchestration — port of pair_flow.py. Setup window
/// 600 s (10 minutes), as upstream.</summary>
public enum PairOutcome { Paired, AlreadyPaired, InvalidSdkToken, WindowClosed }

public sealed record PairResult(PairOutcome Outcome, string? SdkTokenProblem = null);
public sealed record SetupWindow(string BleName, int TimeoutS, bool HasSdkToken);

public static class PairFlow
{
    public const int SetupWindowS = 600;

    public static async Task<PairResult> PairAsync(BleServer transport, Action<SetupWindow> onOpen,
        Action<string> log, bool force = false, int timeoutS = SetupWindowS, CancellationToken ct = default)
    {
        if (DeviceState.LoadJson(DeviceState.PairingFile) != null && !force)
            return new PairResult(PairOutcome.AlreadyPaired);
        string? sdkToken;
        try { sdkToken = DeviceState.SdkToken(); }
        catch (Exception ex) { return new PairResult(PairOutcome.InvalidSdkToken, ex.Message); }

        var ident = Identity.LoadOrCreate();
        var pairing = new PairingSession(ident.SetupNodeId, ident.DeviceId, ident.Mac,
            AppVersion.Value, sdkToken);
        var completed = new TaskCompletionSource();
        var controller = new SetupController(pairing, ident, AppVersion.Value, transport,
            new NetworkInfo(),
            (creds, commit) => MuseApi.VerifyAndSave(creds, commit, sdkToken, ident.SetupNodeId),
            () => completed.TrySetResult());
        transport.Log += log;
        onOpen(new SetupWindow(ident.BleName, timeoutS, sdkToken != null));
        await transport.StartAsync(ident.BleName);
        try
        {
            using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
            timeoutCts.CancelAfter(TimeSpan.FromSeconds(timeoutS));
            await completed.Task.WaitAsync(timeoutCts.Token);
            return new PairResult(PairOutcome.Paired);
        }
        catch (OperationCanceledException)
        {
            return new PairResult(ct.IsCancellationRequested ? PairOutcome.WindowClosed : PairOutcome.WindowClosed);
        }
        finally
        {
            transport.Stop();
        }
    }
}
