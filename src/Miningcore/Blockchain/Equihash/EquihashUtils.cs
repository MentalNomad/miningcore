using System.Numerics;
using Miningcore.Configuration;

namespace Miningcore.Blockchain.Equihash;

public static class EquihashUtils
{
    private static readonly BigInteger MaxTarget = (BigInteger.One << 256) - 1;

    public static string EncodeTarget(double difficulty, EquihashCoinTemplate.EquihashNetworkParams chainConfig)
    {
        if(!double.IsFinite(difficulty) || difficulty <= 0)
            throw new ArgumentOutOfRangeException(nameof(difficulty));

        // Divide by the exact binary difficulty, including fractional assignments on regtest.
        var exponent = Math.ILogB(difficulty) - 52;
        var significand = new BigInteger(Math.ScaleB(difficulty, -exponent));
        var diffOne = new BigInteger(chainConfig.Diff1Value.ToByteArrayUnsigned(), isUnsigned: true, isBigEndian: true);
        var target = exponent < 0 ? (diffOne << -exponent) / significand : diffOne / (significand << exponent);
        var bytes = BigInteger.Min(target, MaxTarget).ToByteArray(isUnsigned: true, isBigEndian: true);
        return Convert.ToHexStringLower(bytes).PadLeft(EquihashConstants.TargetPaddingLength * 2, '0');
    }
}
