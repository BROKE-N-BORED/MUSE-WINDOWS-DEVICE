namespace MuseGadget.Core;

/// <summary>Chunked BLE framing — port of ble_framing.py.
/// Frame: 0xFE, chunk index, total chunks, payload fragment. A packet not
/// starting with 0xFE is a complete, unchunked message.</summary>
public static class BleFraming
{
    public const byte ChunkMagic = 0xFE;
    public const int HeaderBytes = 3;
    public const int MaxPacketBytes = 160;
    public const int MaxChunks = 255;
    public const int MaxMessageBytes = 8192;
    public const int DefaultAttMtu = 23;

    public static List<byte[]> EncodeChunks(byte[] data, int mtu = DefaultAttMtu)
    {
        int notifyMax = Math.Min(mtu > 3 ? mtu - 3 : 20, MaxPacketBytes);
        int usable = notifyMax - HeaderBytes;
        var fragments = new List<byte[]>();
        if (data.Length == 0) fragments.Add(Array.Empty<byte>());
        for (int i = 0; i < data.Length; i += usable)
            fragments.Add(data.Skip(i).Take(usable).ToArray());
        if (fragments.Count > MaxChunks)
            throw new InvalidOperationException($"message needs {fragments.Count} chunks (max {MaxChunks})");
        var packets = new List<byte[]>();
        for (int i = 0; i < fragments.Count; i++)
        {
            var p = new byte[HeaderBytes + fragments[i].Length];
            p[0] = ChunkMagic; p[1] = (byte)i; p[2] = (byte)fragments.Count;
            fragments[i].CopyTo(p, HeaderBytes);
            packets.Add(p);
        }
        return packets;
    }
}

public sealed class ChunkAssembler
{
    private readonly int _maxBytes;
    private readonly List<byte> _buf = new();
    private int _total, _next;
    public ChunkAssembler(int maxBytes = BleFraming.MaxMessageBytes) => _maxBytes = maxBytes;
    public void Reset() { _buf.Clear(); _total = 0; _next = 0; }

    public byte[]? Feed(byte[] packet)
    {
        if (packet.Length < BleFraming.HeaderBytes || packet[0] != BleFraming.ChunkMagic)
            return packet;
        int index = packet[1], total = packet[2];
        var fragment = packet.Skip(BleFraming.HeaderBytes).ToArray();
        if (total == 0) { Reset(); return null; }
        if (index == 0 || total != _total) { Reset(); _total = total; }
        if (index != _next || index >= _total) { Reset(); return null; }
        if (_buf.Count + fragment.Length > _maxBytes) { Reset(); return null; }
        _buf.AddRange(fragment); _next = index + 1;
        if (_next < _total) return null;
        var msg = _buf.ToArray(); Reset(); return msg;
    }
}
