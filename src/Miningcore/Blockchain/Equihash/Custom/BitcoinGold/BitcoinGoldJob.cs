using System.Buffers.Binary;
using Miningcore.Blockchain.Equihash.DaemonResponses;
using Miningcore.Configuration;
using Miningcore.Contracts;
using Miningcore.Crypto.Hashing.Equihash;
using Miningcore.Extensions;
using Miningcore.Stratum;
using Miningcore.Time;
using Miningcore.Util;
using NBitcoin;

namespace Miningcore.Blockchain.Equihash.Custom.BitcoinGold;

public class BitcoinGoldJob : EquihashJob
{
    private readonly byte[] heightAndReserved = new byte[32];
    private string solutionPrefix;

    protected override void BuildCoinbase()
    {
        rewardToPool = Money.Satoshis(BlockTemplate.CoinbaseValue);
        var tx = Transaction.Create(Network.GetNetwork(networkParams.CoinbaseTxNetwork));
        tx.Version = txVersion;
        tx.Inputs.Add(TxIn.CreateCoinbase(checked((int) BlockTemplate.Height)));
        tx.Outputs.Add(rewardToPool, poolAddressDestination);

        if(!string.IsNullOrEmpty(BlockTemplate.DefaultWitnessCommitment))
        {
            tx.Inputs[0].WitScript = new WitScript(new[] { new byte[32] });
            tx.Outputs.Add(Money.Zero, Script.FromHex(BlockTemplate.DefaultWitnessCommitment));
        }

        // The header commits to the txid. The submitted block carries the witness.
        coinbaseInitialHash = tx.GetHash().ToBytes();
        coinbaseInitial = tx.ToBytes();
    }

    protected override byte[] SerializeHeader(uint nTime, string nonce)
    {
        var header = new EquihashBlockHeader
        {
            Version = (int) BlockTemplate.Version,
            Bits = new Target(BlockTemplate.Bits.HexToByteArray()),
            HashPrevBlock = uint256.Parse(BlockTemplate.PreviousBlockhash),
            HashMerkleRoot = new uint256(merkleRoot),
            HashReserved = heightAndReserved,
            NTime = nTime,
            Nonce = nonce
        };

        return header.ToBytes();
    }

    protected override byte[] SerializeBlock(Span<byte> header, Span<byte> coinbase, Span<byte> solution)
    {
        using var stream = new MemoryStream();
        var writer = new BitcoinStream(stream, true);
        stream.Write(header);
        stream.Write(solution);
        uint transactionCount = checked((uint) BlockTemplate.Transactions.Length + 1);
        writer.ReadWriteAsVarInt(ref transactionCount);
        stream.Write(coinbase);
        stream.Write(BuildRawTransactionBuffer());
        return stream.ToArray();
    }

    protected override (Share Share, string BlockHex) ProcessShareInternal(StratumConnection worker,
        string nonce, uint nTime, string solution)
    {
        if(!solution.StartsWith(solutionPrefix, StringComparison.OrdinalIgnoreCase))
            throw new StratumException(StratumError.Other, "incorrect Equihash solution length prefix");

        return base.ProcessShareInternal(worker, nonce, nTime, solution);
    }

    public override void Init(EquihashBlockTemplate blockTemplate, string jobId,
        PoolConfig poolConfig, ClusterConfig clusterConfig, IMasterClock clock,
        IDestination poolAddressDestination, Network network, EquihashSolver solver)
    {
        Contract.RequiresNonNull(blockTemplate);
        Contract.RequiresNonNull(poolConfig);
        Contract.RequiresNonNull(clusterConfig);
        Contract.RequiresNonNull(clock);
        Contract.RequiresNonNull(poolAddressDestination);
        Contract.RequiresNonNull(solver);
        Contract.Requires<ArgumentException>(!string.IsNullOrEmpty(jobId));

        this.clock = clock;
        this.poolAddressDestination = poolAddressDestination;
        this.network = network;
        this.solver = solver;
        coin = poolConfig.Template.As<EquihashCoinTemplate>();
        networkParams = coin.GetNetwork(network.ChainName);
        BlockTemplate = blockTemplate;
        JobId = jobId;

        var expectedN = network.ChainName == ChainName.Regtest ? 96 : 144;
        if(blockTemplate.EquihashN != expectedN || blockTemplate.EquihashK != 5)
            throw new InvalidOperationException($"BTG block template must advertise Equihash {expectedN},5 for {network.Name}");

        solutionPrefix = networkParams.SolutionSize.ToString("x2", System.Globalization.CultureInfo.InvariantCulture);
        blockTargetValue = string.IsNullOrEmpty(BlockTemplate.Target)
            ? new Target(BlockTemplate.Bits.HexToByteArray()).ToUInt256()
            : new uint256(BlockTemplate.Target);
        Difficulty = (double) new BigRational(networkParams.Diff1BValue, blockTargetValue.ToBytes().AsSpan().ToBigInteger());

        BuildCoinbase();
        var txids = new List<uint256> { new(coinbaseInitialHash) };
        txids.AddRange(BlockTemplate.Transactions.Select(tx => uint256.Parse(tx.TxId)));
        merkleRoot = MerkleNode.GetRoot(txids).Hash.ToBytes();
        BinaryPrimitives.WriteUInt32LittleEndian(heightAndReserved, BlockTemplate.Height);

        jobParams = new object[]
        {
            JobId,
            BlockTemplate.Version.ReverseByteOrder().ToStringHex8(),
            BlockTemplate.PreviousBlockhash.HexToReverseByteArray().ToHexString(),
            merkleRoot.ToHexString(),
            heightAndReserved.ToHexString(),
            BlockTemplate.CurTime.ReverseByteOrder().ToStringHex8(),
            BlockTemplate.Bits.HexToReverseByteArray().ToHexString(),
            false
        };
        Miningcore.Mining.CandidateShareCredit.Initialize(this);
    }
}
