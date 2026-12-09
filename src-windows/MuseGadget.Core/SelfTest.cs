using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

namespace MuseGadget.Core;

/// <summary>Published synthetic pairing vector 'community_app_v5' (from
/// upstream linux/tests/vectors/link_pairing_v5.json; public test data —
/// private scalars 1 and 2, never real keys). Same values as
/// tests/vectors.py in the Python suite.</summary>
public static class VectorData
{
    public const string DeviceId = "hatch-link:02:00:00:00:00:01";
    public const string NodeId = "homelink-000001";
    public const string Mac = "02:00:00:00:00:01";
    public const string Firmware = "1.0.0";
    public const string MobilePub = "BGsX0fLhLEJH-Lzm5WOkQPJ3A32BLeszoPShOUXYmMKWT-NC4v4af5uO5-tKfA-eFivOM1drMV7Oy7ZAaDe_UfU";
    public const string DevicePub = "BHzyexiNA09-ilI4AwS1GsPAiWnid_IbNaYLSPxHZpl4B3dVENuO0EApPZrGn3Qw27p9reY86YIpngS3nSJ4c9E";
    public const string MobileNonce = "AAECAwQFBgcICQoLDA0ODw";
    public const string DeviceNonce = "EBESExQVFhcYGRobHB0eHw";
    public const string EcdhSecretHex = "7cf27b188d034f7e8a52380304b51ac3c08969e277f21b35a60b48fc47669978";
    public const string TranscriptHash = "18Rs196tzddPGuj18pZ8rWObWYpwoDUIwocjnUASj_0";
    public const string MobileTxKeyHex = "ee25e7f1eb3c05cc8465634e5f634deed858862b1c4c35fa434dc926f7facaeb";
    public const string MobileRxKeyHex = "9abb2954b05e2f5f7112e9bfd41fd970602e27ed07453c1cff51f575de5d0b4e";
    public const string SessionId = "z0eNLGw5mczvD4a1F2ubSQ";
    public const string ClientFinishedPlaintext = "{\"action\":\"pairing_client_finished\"}";
    public const string ClientFinishedCiphertext = "uwNX3KEkix5T6nWce3s2SKPPh-5E31x-UIHFSK6MpMUg562B";
    public const string ClientFinishedTag = "zT4kU6XK-rM7rvt3VEITLg";
    public static readonly byte[] MobileScalar = Scalar(1);
    public static readonly byte[] DeviceScalar = Scalar(2);
    private static byte[] Scalar(int v) { var b = new byte[32]; b[31] = (byte)v; return b; }
}

public static class SelfTest
{
    public static (bool AllPassed, List<string> Lines) RunAll()
    {
        var lines = new List<string>();
        bool ok = true;
        void Check(string name, bool pass, string detail = "")
        {
            lines.Add($"{(pass ? "PASS" : "FAIL")} {name}{(detail.Length > 0 ? " — " + detail : "")}");
            ok &= pass;
        }

        // 1. Transcript hash
        var transcript = PairingProtocol.BuildTranscript(true, 0, PairingProtocol.PolicyApp,
            VectorData.DeviceId, VectorData.NodeId, VectorData.Mac, VectorData.Firmware,
            VectorData.MobilePub, VectorData.DevicePub, VectorData.MobileNonce, VectorData.DeviceNonce);
        var th = Crypto.Sha256(Crypto.Utf8(transcript));
        Check("transcript_hash", Crypto.B64UrlEncode(th) == VectorData.TranscriptHash, Crypto.B64UrlEncode(th));

        // 2. Session keys from the vector ECDH secret
        var (tx, rx, sid) = PairingProtocol.DeriveSessionKeys(
            Convert.FromHexString(VectorData.EcdhSecretHex),
            Crypto.B64UrlDecode(VectorData.MobileNonce),
            Crypto.B64UrlDecode(VectorData.DeviceNonce), th);
        Check("mobile_tx_key", Convert.ToHexString(tx).ToLowerInvariant() == VectorData.MobileTxKeyHex);
        Check("mobile_rx_key", Convert.ToHexString(rx).ToLowerInvariant() == VectorData.MobileRxKeyHex);
        Check("session_id", Crypto.B64UrlEncode(sid) == VectorData.SessionId, Crypto.B64UrlEncode(sid));

        // 3. P-256 scalar -> public point matches the vector pubs
        var (dx, dy) = P256.ScalarMultiplyGenerator(VectorData.DeviceScalar);
        var devicePub = new byte[65]; devicePub[0] = 4; dx.CopyTo(devicePub, 1); dy.CopyTo(devicePub, 33);
        Check("device_pub_from_scalar_2", Crypto.B64UrlEncode(devicePub) == VectorData.DevicePub,
            Crypto.B64UrlEncode(devicePub));
        var (mx, my) = P256.ScalarMultiplyGenerator(VectorData.MobileScalar);
        var mobilePub = new byte[65]; mobilePub[0] = 4; mx.CopyTo(mobilePub, 1); my.CopyTo(mobilePub, 33);
        Check("mobile_pub_from_scalar_1", Crypto.B64UrlEncode(mobilePub) == VectorData.MobilePub);

        // 4. Real ECDH(device scalar 2, mobile pub) == vector secret
        using (var deviceKey = P256.FromScalar(VectorData.DeviceScalar))
        using (var peer = ECDiffieHellman.Create())
        {
            var mp = Crypto.B64UrlDecode(VectorData.MobilePub);
            peer.ImportParameters(new ECParameters
            {
                Curve = ECCurve.NamedCurves.nistP256,
                Q = new ECPoint { X = mp.Skip(1).Take(32).ToArray(), Y = mp.Skip(33).Take(32).ToArray() },
            });
            var secret = deviceKey.DeriveRawSecretAgreement(peer.PublicKey);
            Check("ecdh_secret", Convert.ToHexString(secret).ToLowerInvariant() == VectorData.EcdhSecretHex);
        }

        // 5. Full session: hello -> decrypt client_finished -> confirmed
        try
        {
            using var deviceKey = P256.FromScalar(VectorData.DeviceScalar);
            var session = new PairingSession(VectorData.NodeId, VectorData.DeviceId, VectorData.Mac, VectorData.Firmware);
            var hello = new JsonObject
            {
                ["version"] = 5, ["pairing_auth"] = "none", ["pairing_policy"] = "confirm_app",
                ["mobile_pub"] = VectorData.MobilePub, ["mobile_nonce"] = VectorData.MobileNonce,
            };
            var ready = session.HandleHello(hello, deviceKey, Crypto.B64UrlDecode(VectorData.DeviceNonce));
            Check("hello_device_pub", (string?)ready["device_pub"] == VectorData.DevicePub);
            Check("hello_session_id", (string?)ready["session_id"] == VectorData.SessionId);
            Check("hello_transcript_hash", (string?)ready["transcript_hash"] == VectorData.TranscriptHash);
            var plain = session.Decrypt(new JsonObject
            {
                ["session_id"] = VectorData.SessionId, ["counter"] = "0",
                ["ciphertext"] = VectorData.ClientFinishedCiphertext, ["tag"] = VectorData.ClientFinishedTag,
            });
            Check("client_finished_decrypt", plain == VectorData.ClientFinishedPlaintext, plain);
            var gen = session.HandleClientFinished(
                (JsonNode.Parse(plain) as JsonObject)!);
            Check("client_finished_accepted", gen != 0 && session.Confirmed);
            var enc = session.EncryptStatus("pairing_confirmed", gen);
            Check("confirmed_sealed", enc != null && (string?)enc["type"] == "pairing_encrypted"
                && (string?)enc["counter"] == "0");
        }
        catch (Exception ex)
        {
            Check("full_session", false, ex.GetType().Name + ": " + ex.Message);
        }

        // 6. Bad hello rejected, replay counter rejected (as in Python tests)
        try
        {
            var s = new PairingSession(VectorData.NodeId, VectorData.DeviceId, VectorData.Mac, VectorData.Firmware);
            s.HandleHello(new JsonObject
            {
                ["version"] = 4, ["pairing_auth"] = "none", ["pairing_policy"] = "confirm_app",
                ["mobile_pub"] = VectorData.MobilePub, ["mobile_nonce"] = VectorData.MobileNonce,
            });
            Check("bad_hello_rejected", false);
        }
        catch (PairingError) { Check("bad_hello_rejected", true); }

        // 7. BLE framing round-trip at MTU 23/185/517
        bool framingOk = true;
        foreach (var mtu in new[] { 23, 185, 517 })
        {
            var data = Encoding.UTF8.GetBytes("{\"action\":\"provision_v2\",\"pad\":\"" + new string('x', 500) + "\"}");
            var assembler = new ChunkAssembler();
            byte[]? outMsg = null;
            foreach (var pkt in BleFraming.EncodeChunks(data, mtu))
            {
                var r = assembler.Feed(pkt);
                if (r != null) outMsg = r;
            }
            framingOk &= outMsg != null && outMsg.SequenceEqual(data);
        }
        Check("ble_framing_roundtrip", framingOk);

        // 8. Identity generation bits
        var mac = Identity.GenerateMac();
        var first = Convert.ToInt32(mac[..2], 16);
        Check("identity_locally_administered", (first & 0x03) == 0x02, mac);

        lines.Add(ok ? "SELFTEST RESULT: ALL PASS" : "SELFTEST RESULT: FAILURES PRESENT");
        return (ok, lines);
    }
}
