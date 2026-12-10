using System;
using System.Collections.Generic;
using System.Numerics;
using BitcoinBlockTransaction = Miningcore.Blockchain.Bitcoin.DaemonResponses.BitcoinBlockTransaction;
using Miningcore.Blockchain.Equihash;
using Miningcore.Blockchain.Equihash.Custom.BitcoinGold;
using Miningcore.Blockchain.Equihash.DaemonResponses;
using Miningcore.Configuration;
using Miningcore.Crypto.Hashing.Equihash;
using Miningcore.Time;
using NBitcoin;
using Xunit;

namespace Miningcore.Tests.Blockchain;

public class BitcoinGoldJobTests
{
    private const string DiffOne = "0007ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
    private static readonly EquihashCoinTemplate.EquihashNetworkParams Mainnet = new()
    {
        Diff1 = DiffOne, SolutionSize = 100, SolutionPreambleSize = 1, CoinbaseTxNetwork = "main"
    };

    private sealed class InspectableJob : BitcoinGoldJob
    {
        public Transaction Coinbase => Transaction.Load(coinbaseInitial, Network.Main);
        public byte[] Header => SerializeHeader(BlockTemplate.CurTime, new string('0', 64));
    }

    private static InspectableJob Initialize(string commitment, string target, int? n)
    {
        var pool = new PoolConfig
        {
            Template = new EquihashCoinTemplate
            {
                Symbol = "BTG", Networks = new Dictionary<string, EquihashCoinTemplate.EquihashNetworkParams> { ["main"] = Mainnet }
            }
        };
        var template = new EquihashBlockTemplate
        {
            Height = 536200, Version = 0x20000000, CurTime = 1530655166,
            Bits = "1d285bed", Target = target, PreviousBlockhash = uint256.One.ToString(),
            EquihashN = n, EquihashK = 5, CoinbaseValue = 312500123,
            Transactions = Array.Empty<BitcoinBlockTransaction>(), DefaultWitnessCommitment = commitment
        };
        var job = new InspectableJob();
        job.Init(template, "1", pool, new ClusterConfig(), new StandardClock(),
            new ScriptId(new byte[20]), Network.Main, new EquihashSolver_144_5("BgoldPoW"));
        return job;
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public void CoinbaseAndNotifyUseTheSameTxidWithOrWithoutWitness(bool withWitness)
    {
        var commitment = withWitness ? "6a24aa21a9ed" + new string('a', 64) : null;
        var job = Initialize(commitment, null, 144);
        var tx = job.Coinbase;
        var notify = (object[]) job.GetJobParams(true);
        Assert.Equal(Money.Satoshis(312500123), tx.Outputs[0].Value);
        Assert.Equal(new ScriptId(new byte[20]).ScriptPubKey, tx.Outputs[0].ScriptPubKey);
        Assert.Equal(tx.GetHash().ToBytes(), job.Header[36..68]);
        Assert.Equal(Convert.ToHexStringLower(job.Header[36..68]), notify[3]);
        Assert.Equal("882e0800" + new string('0', 56), notify[4]);
        Assert.Equal(Convert.ToHexStringLower(job.Header[68..100]), notify[4]);
        Assert.Equal(withWitness, tx.HasWitness);
        Assert.Equal(withWitness ? 2 : 1, tx.Outputs.Count);
        if(withWitness)
        {
            Assert.NotEqual(tx.GetHash(), tx.GetWitHash());
            Assert.Equal(new byte[32], Assert.Single(tx.Inputs[0].WitScript.Pushes));
            Assert.Equal(Script.FromHex(commitment), tx.Outputs[1].ScriptPubKey);
        }
        Assert.Equal(job.Difficulty, Initialize(commitment, new Target(0x1d285bed).ToUInt256().ToString(), 144).Difficulty);
    }

    [Theory]
    [InlineData(96)]
    [InlineData(200)]
    [InlineData(null)]
    public void DeclinesIncompatibleMainnetWork(int? n) =>
        Assert.Throws<InvalidOperationException>(() => Initialize(null, null, n));

    [Theory]
    [InlineData(1.0, 1)]
    [InlineData(0.125, 8)]
    [InlineData(1.0 / 4096, 4096)]
    [InlineData(1.0 / 16384, 16384)]
    public void EncodesFractionalDifficultyAcrossTheFullTarget(double difficulty, int multiplier)
    {
        var diffOne = new BigInteger(Convert.FromHexString(DiffOne), isUnsigned: true, isBigEndian: true);
        var expected = BigInteger.Min(diffOne * multiplier, (BigInteger.One << 256) - 1);
        var target = Convert.FromHexString(EquihashUtils.EncodeTarget(difficulty, Mainnet));
        Assert.Equal(32, target.Length);
        Assert.Equal(expected, new BigInteger(target, isUnsigned: true, isBigEndian: true));
    }
}
