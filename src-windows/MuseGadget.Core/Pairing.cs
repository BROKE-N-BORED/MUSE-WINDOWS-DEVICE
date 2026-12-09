using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MuseGadget.Core;

/// <summary>Community pairing v5 — C# port of the verified Python
/// implementation (src/muse_gadget_win/pairing.py). P-256 ECDH,
/// HKDF-SHA256, AES-256-GCM, policy confirm_app, pairing_auth "none",
/// epoch 0. Cannot stop an active MITM — same warning as upstream.</summary>
public sealed class PairingError : Exception
{
    public string Status { get; }
    public PairingError(string status) : base(status) => Status = status;
}

public enum PairingState { Idle, WaitClientFinished, Ready, Provisioning }

public static class PairingProtocol
{
    public const int Version = 5;
    public const string Model = "hatch_link";
    public const string Suite = "p256-hkdf-sha256-aes-gcm-v1";
    public const string PolicyApp = "confirm_app";
    public const string PolicyButton = "confirm_press";
    public const string AuthCommunity = "none";
    public const string AuthOfficial = "fleet_ecdsa_p256_v1";
    public const string RecordLabel = "hatch-link ble setup v1";
    public const string ErrorInvalidHello = "error_pairing_invalid_hello";
    public const string ErrorDecrypt = "error_pairing_decrypt";

    public static string BuildTranscript(bool community, long authEpoch, string policy,
        string deviceId, string nodeId, string mac, string firmwareVersion,
        string mobilePub, string devicePub, string mobileNonce, string deviceNonce)
    {
        bool button = policy == PolicyButton;
        if (!button && !(community && policy == PolicyApp))
            throw new ArgumentException($"unsupported pairing policy: {policy}");
        if (community ? authEpoch != 0 : authEpoch <= 0)
            throw new ArgumentException($"invalid auth epoch: {authEpoch}");
        var fields = new[] { deviceId, nodeId, mac, firmwareVersion, mobilePub, devicePub, mobileNonce, deviceNonce };
        if (fields.Any(string.IsNullOrEmpty)) throw new ArgumentException("transcript fields must be non-empty");
        return string.Join("\n", new[]
        {
            $"hatch-link-pairing-v{Version}", $"version={Version}",
            "initiator_role=mobile", "responder_role=link",
            $"device_id={deviceId}", $"node_id={nodeId}", $"mac={mac}",
            $"model={Model}", $"firmware_version={firmwareVersion}",
            $"selected_cipher_suite={Suite}",
            $"pairing_auth={(community ? AuthCommunity : AuthOfficial)}",
            $"pairing_auth_epoch={authEpoch}", $"pairing_policy={policy}",
            $"confirm_timeout_seconds={(button ? 60 : 0)}",
            $"mobile_pub={mobilePub}", $"device_pub={devicePub}",
            $"mobile_nonce={mobileNonce}", $"device_nonce={deviceNonce}",
        });
    }

    /// <summary>(mobile_tx_key, mobile_rx_key, session_id). The device
    /// decrypts with mobile_tx and encrypts with mobile_rx (upstream naming).</summary>
    public static (byte[] MobileTx, byte[] MobileRx, byte[] SessionId) DeriveSessionKeys(
        byte[] ecdhSecret, byte[] mobileNonce, byte[] deviceNonce, byte[] transcriptHash)
    {
        var saltInput = mobileNonce.Concat(deviceNonce).Concat(transcriptHash).ToArray();
        var salt = Crypto.Sha256(saltInput);
        var sessionSecret = Crypto.HkdfDerive(salt, ecdhSecret, Crypto.Utf8(RecordLabel), 32);
        var mobileTx = Crypto.HkdfExpand(sessionSecret, Crypto.Utf8("mobile->device"), 32);
        var mobileRx = Crypto.HkdfExpand(sessionSecret, Crypto.Utf8("device->mobile"), 32);
        var sidInput = Crypto.Utf8("hatch-link session id v1").Concat(transcriptHash).Concat(ecdhSecret).ToArray();
        var sessionId = Crypto.Sha256(sidInput).Take(16).ToArray();
        return (mobileTx, mobileRx, sessionId);
    }

    public static byte[] RecordNonce(int direction, ulong counter)
    {
        var nonce = new byte[12];
        nonce[0] = (byte)direction;
        var be = BitConverter.GetBytes(counter);
        if (BitConverter.IsLittleEndian) Array.Reverse(be);
        be.CopyTo(nonce, 4);
        return nonce;
    }

    public static string RecordAad(string sessionIdB64, int direction, ulong counter) =>
        $"{RecordLabel}|{sessionIdB64}|{(direction == 0 ? "m2d" : "d2m")}|{counter}";
}

public static class P256
{
    public static ECDiffieHellman FromScalar(byte[] scalar)
    {
        var key = ECDiffieHellman.Create(ECCurve.NamedCurves.nistP256);
        // Derive the public point by scalar-multiplying via a throwaway
        // agreement is not available; use ECParameters import with Q
        // computed by ECDsa signing-key import path: create from scalar
        // using IncrementalHash is overkill — .NET accepts D-only import
        // on Windows CNG and OpenSSL; to stay portable we compute Q with
        // the built-in curve via ECDH against the generator using
        // System's EC point multiplication through ECParameters import
        // after deriving Q from a temp key exchange is not possible.
        // Portable approach: use BouncyCastle-free manual Jacobian math.
        var q = ScalarMultiplyGenerator(scalar);
        key.ImportParameters(new ECParameters
        {
            Curve = ECCurve.NamedCurves.nistP256,
            D = scalar,
            Q = new ECPoint { X = q.X, Y = q.Y },
        });
        return key;
    }

    public static (byte[] X, byte[] Y) ScalarMultiplyGenerator(byte[] scalar)
    {
        // Affine/Jacobian multiplication on P-256 with BigInteger — used
        // only for key import and the self-test vector, not per-message.
        var p = Hex("FFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF");
        var a = Hex("FFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFC");
        var gx = Hex("6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296");
        var gy = Hex("4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5");
        var k = new System.Numerics.BigInteger(scalar.Reverse().Concat(new byte[] { 0 }).ToArray());
        // Jacobian doubling/addition
        System.Numerics.BigInteger.ModPow(1, 1, p); // no-op keep imports warm
        var (rx, ry, rz) = (System.Numerics.BigInteger.Zero, System.Numerics.BigInteger.One, System.Numerics.BigInteger.Zero);
        var bits = scalar.SelectMany(b => Enumerable.Range(0, 8).Select(i => (b >> (7 - i)) & 1)).ToArray();
        foreach (var bit in bits)
        {
            (rx, ry, rz) = Double(rx, ry, rz, a, p);
            if (bit == 1) (rx, ry, rz) = Add(rx, ry, rz, gx, gy, a, p);
        }
        if (rz == 0) throw new InvalidOperationException("point at infinity");
        var zInv = ModInverse(rz, p);
        var zInv2 = zInv * zInv % p;
        var x = Mod(rx * zInv2, p);
        var y = Mod(ry * zInv2 % p * zInv, p);
        return (To32(x), To32(y));
    }

    private static System.Numerics.BigInteger Hex(string h) =>
        new(Convert.FromHexString(h).Reverse().Concat(new byte[] { 0 }).ToArray());
    private static byte[] To32(System.Numerics.BigInteger v)
    {
        var b = v.ToByteArray(isUnsigned: true, isBigEndian: true);
        return b.Length == 32 ? b : b.Skip(b.Length - 32).ToArray().PadLeft32();
    }
    private static System.Numerics.BigInteger Mod(System.Numerics.BigInteger v, System.Numerics.BigInteger p) =>
        ((v % p) + p) % p;
    private static System.Numerics.BigInteger ModInverse(System.Numerics.BigInteger v, System.Numerics.BigInteger p) =>
        System.Numerics.BigInteger.ModPow(v, p - 2, p);

    private static (System.Numerics.BigInteger, System.Numerics.BigInteger, System.Numerics.BigInteger) Double(
        System.Numerics.BigInteger x, System.Numerics.BigInteger y, System.Numerics.BigInteger z,
        System.Numerics.BigInteger a, System.Numerics.BigInteger p)
    {
        if (z == 0 || y == 0) return (0, 1, 0);
        var yy = y * y % p; var s = 4 * x % p * yy % p; var m = (3 * x % p * x + a * System.Numerics.BigInteger.Pow(z, 4)) % p;
        var nx = Mod(m * m - 2 * s, p);
        var ny = Mod(m * (s - nx) - 8 * yy % p * yy, p);
        var nz = 2 * y % p * z % p;
        return (nx, ny, nz);
    }

    private static (System.Numerics.BigInteger, System.Numerics.BigInteger, System.Numerics.BigInteger) Add(
        System.Numerics.BigInteger x1, System.Numerics.BigInteger y1, System.Numerics.BigInteger z1,
        System.Numerics.BigInteger x2, System.Numerics.BigInteger y2,
        System.Numerics.BigInteger a, System.Numerics.BigInteger p)
    {
        if (z1 == 0) return (x2, y2, System.Numerics.BigInteger.One);
        var z1z1 = z1 * z1 % p; var u2 = x2 * z1z1 % p; var s2 = y2 * z1 % p * z1z1 % p;
        var h = Mod(u2 - x1, p); var r = Mod(s2 - y1, p);
        if (h == 0) return r == 0 ? Double(x1, y1, z1, a, p) : (0, 1, 0);
        var hh = h * h % p; var hhh = h * hh % p; var v = x1 * hh % p;
        var nx = Mod(r * r - hhh - 2 * v, p);
        var ny = Mod(r * (v - nx) - y1 * hhh, p);
        var nz = z1 * h % p;
        return (nx, ny, nz);
    }
}

internal static class BytePad
{
    public static byte[] PadLeft32(this byte[] b)
    {
        if (b.Length >= 32) return b;
        var outb = new byte[32];
        b.CopyTo(outb, 32 - b.Length);
        return outb;
    }
}

public sealed class PairingSession
{
    private const int ToDevice = 0, FromDevice = 1;
    private readonly object _lock = new();
    private readonly string _nodeId, _deviceId, _mac, _firmware, _sdkToken;
    private PairingState _state = PairingState.Idle;
    private long _generation;
    private DateTimeOffset _deadline = DateTimeOffset.MinValue;
    private byte[]? _rxKey, _txKey;
    private string _sessionIdB64 = "";
    private ulong _rxCounter, _txCounter;

    public PairingSession(string nodeId, string deviceId, string mac, string firmwareVersion, string? sdkToken = null)
    {
        _nodeId = nodeId; _deviceId = deviceId; _mac = mac;
        _firmware = string.IsNullOrEmpty(firmwareVersion) ? "unknown" : firmwareVersion;
        _sdkToken = sdkToken ?? "";
    }

    public JsonObject DeviceInfo() => new()
    {
        ["device_id"] = _deviceId, ["mac"] = _mac, ["model"] = PairingProtocol.Model,
        ["pairing_protocol"] = PairingProtocol.Version, ["pairing_auth"] = PairingProtocol.AuthCommunity,
        ["pairing_auth_epoch"] = 0, ["pairing_policy"] = PairingProtocol.PolicyApp,
    };

    public PairingState State { get { lock (_lock) { ExpireLocked(); return _state; } } }
    public bool Confirmed => State is PairingState.Ready or PairingState.Provisioning;
    public bool IsCurrent(long generation) { lock (_lock) return generation != 0 && generation == _generation; }
    public void Reset() { lock (_lock) ResetLocked(); }

    public JsonObject HandleHello(JsonObject message, ECDiffieHellman? deviceKeyOverride = null, byte[]? deviceNonceOverride = null)
    {
        bool versionOk = message["version"] is JsonValue v
            && v.GetValueKind() == System.Text.Json.JsonValueKind.Number
            && double.TryParse(v.ToString(), NumberStyles.Any, CultureInfo.InvariantCulture, out var d)
            && d == PairingProtocol.Version;
        if (!versionOk || (string?)message["pairing_auth"] != PairingProtocol.AuthCommunity
            || (string?)message["pairing_policy"] != PairingProtocol.PolicyApp)
            throw new PairingError(PairingProtocol.ErrorInvalidHello);
        lock (_lock)
        {
            ResetLocked();
            byte[] mobilePub, mobileNonce;
            try
            {
                mobilePub = Crypto.B64UrlDecode((string)message["mobile_pub"]!);
                mobileNonce = Crypto.B64UrlDecode((string)message["mobile_nonce"]!);
                if (mobilePub.Length != 65 || mobilePub[0] != 0x04 || mobileNonce.Length != 16)
                    throw new FormatException("invalid hello key material");
            }
            catch { ResetLocked(); throw new PairingError(PairingProtocol.ErrorInvalidHello); }

            using var deviceKey = deviceKeyOverride ?? ECDiffieHellman.Create(ECCurve.NamedCurves.nistP256);
            var dp = deviceKey.ExportParameters(false);
            var devicePub = new byte[65];
            devicePub[0] = 0x04;
            dp.Q.X!.CopyTo(devicePub, 1); dp.Q.Y!.CopyTo(devicePub, 33);
            var deviceNonce = deviceNonceOverride ?? RandomNumberGenerator.GetBytes(16);

            var transcript = PairingProtocol.BuildTranscript(true, 0, PairingProtocol.PolicyApp,
                _deviceId, _nodeId, _mac, _firmware,
                Crypto.B64UrlEncode(mobilePub), Crypto.B64UrlEncode(devicePub),
                Crypto.B64UrlEncode(mobileNonce), Crypto.B64UrlEncode(deviceNonce));
            var transcriptHash = Crypto.Sha256(Crypto.Utf8(transcript));

            using var peer = ECDiffieHellman.Create();
            peer.ImportParameters(new ECParameters
            {
                Curve = ECCurve.NamedCurves.nistP256,
                Q = new ECPoint { X = mobilePub.Skip(1).Take(32).ToArray(), Y = mobilePub.Skip(33).Take(32).ToArray() },
            });
            var secret = deviceKey.DeriveRawSecretAgreement(peer.PublicKey);
            var (rx, tx, sid) = PairingProtocol.DeriveSessionKeys(secret, mobileNonce, deviceNonce, transcriptHash);
            _rxKey = rx; _txKey = tx;
            _sessionIdB64 = Crypto.B64UrlEncode(sid);
            _rxCounter = _txCounter = 0;
            _state = PairingState.WaitClientFinished;
            _deadline = DateTimeOffset.UtcNow.AddSeconds(60);
            return new JsonObject
            {
                ["type"] = "pairing_ready", ["version"] = PairingProtocol.Version,
                ["device_id"] = _deviceId, ["node_id"] = _nodeId, ["mac"] = _mac,
                ["model"] = PairingProtocol.Model, ["firmware_version"] = _firmware,
                ["pairing_auth"] = PairingProtocol.AuthCommunity, ["pairing_auth_epoch"] = 0,
                ["pairing_policy"] = PairingProtocol.PolicyApp,
                ["device_pub"] = Crypto.B64UrlEncode(devicePub),
                ["device_nonce"] = Crypto.B64UrlEncode(deviceNonce),
                ["transcript_hash"] = Crypto.B64UrlEncode(transcriptHash),
                ["session_id"] = _sessionIdB64,
            };
        }
    }

    public string Decrypt(JsonObject envelope)
    {
        lock (_lock)
        {
            if (ExpireLocked() || _state == PairingState.Idle || _rxKey == null)
            { ResetLocked(); throw new PairingError(PairingProtocol.ErrorDecrypt); }
            try
            {
                if ((string?)envelope["session_id"] != _sessionIdB64) throw new FormatException("wrong session");
                if (!ulong.TryParse((string?)envelope["counter"], NumberStyles.None, CultureInfo.InvariantCulture, out var counter))
                    throw new FormatException("invalid counter");
                if (counter != _rxCounter) throw new FormatException("unexpected counter");
                var ct = Crypto.B64UrlDecode((string)envelope["ciphertext"]!, 16384);
                var tag = Crypto.B64UrlDecode((string)envelope["tag"]!);
                if (tag.Length != 16) throw new FormatException("invalid tag length");
                var pt = new byte[ct.Length];
                using var gcm = new AesGcm(_rxKey, 16);
                gcm.Decrypt(PairingProtocol.RecordNonce(ToDevice, counter), ct, tag, pt,
                    Crypto.Utf8(PairingProtocol.RecordAad(_sessionIdB64, ToDevice, counter)));
                _rxCounter++;
                return Encoding.UTF8.GetString(pt);
            }
            catch (PairingError) { throw; }
            catch { ResetLocked(); throw new PairingError(PairingProtocol.ErrorDecrypt); }
        }
    }

    public long HandleClientFinished(JsonObject command)
    {
        lock (_lock)
        {
            bool ok = command.Count == 1 && (string?)command["action"] == "pairing_client_finished"
                      && !ExpireLocked() && _state == PairingState.WaitClientFinished && _rxCounter == 1;
            if (!ok) { ResetLocked(); return 0; }
            _generation++;
            _state = PairingState.Ready;
            _deadline = DateTimeOffset.UtcNow.AddSeconds(120);
            return _generation;
        }
    }

    public long MarkProvisioning()
    {
        lock (_lock)
        {
            if (!ExpireLocked() && _state == PairingState.Ready)
            {
                _generation++; _state = PairingState.Provisioning;
                _deadline = DateTimeOffset.UtcNow.AddSeconds(120);
            }
            return _state == PairingState.Provisioning ? _generation : 0;
        }
    }

    public bool ExtendProvisioning(long generation)
    {
        lock (_lock)
        {
            bool valid = ProvisioningLocked(generation);
            if (valid) _deadline = DateTimeOffset.UtcNow.AddSeconds(120);
            return valid;
        }
    }

    public bool CommitProvisioning(long generation, Func<bool> commit)
    {
        lock (_lock) return ProvisioningLocked(generation) && commit();
    }

    public JsonObject? EncryptJson(string plaintext, long generation = 0)
    {
        lock (_lock)
        {
            if ((generation != 0 && generation != _generation) || ExpireLocked() || _state == PairingState.Idle || _txKey == null)
                return null;
            var counter = _txCounter;
            var pt = Crypto.Utf8(plaintext);
            var ct = new byte[pt.Length]; var tag = new byte[16];
            using var gcm = new AesGcm(_txKey, 16);
            gcm.Encrypt(PairingProtocol.RecordNonce(FromDevice, counter), pt, ct, tag,
                Crypto.Utf8(PairingProtocol.RecordAad(_sessionIdB64, FromDevice, counter)));
            _txCounter++;
            return new JsonObject
            {
                ["type"] = "pairing_encrypted", ["session_id"] = _sessionIdB64,
                ["counter"] = counter.ToString(CultureInfo.InvariantCulture),
                ["ciphertext"] = Crypto.B64UrlEncode(ct), ["tag"] = Crypto.B64UrlEncode(tag),
            };
        }
    }

    public JsonObject? EncryptStatus(string status, long generation = 0)
    {
        var msg = new JsonObject { ["type"] = "status", ["status"] = status };
        if (_sdkToken.Length > 0 && status == "pairing_confirmed") msg["sdk_token"] = _sdkToken;
        return EncryptJson(msg.ToJsonString(), generation);
    }

    private bool ProvisioningLocked(long g) =>
        g != 0 && g == _generation && !ExpireLocked() && _state == PairingState.Provisioning;
    private void ResetLocked() { _generation++; ClearLocked(); }
    private void ClearLocked()
    {
        _state = PairingState.Idle; _deadline = DateTimeOffset.MinValue;
        _rxKey = _txKey = null; _sessionIdB64 = ""; _rxCounter = _txCounter = 0;
    }
    private bool ExpireLocked()
    {
        if (_state == PairingState.Idle || DateTimeOffset.UtcNow <= _deadline) return false;
        ClearLocked(); return true;
    }
}
