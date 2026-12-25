# Bitcoin Gold pool operation

Use `"coin": "bitcoin-gold"` with a synchronized BTG Core node and a pool wallet on the same network. Mainnet and public testnet use Equihash 144,5 with the eight-byte personalization `BgoldPoW`. The pool assigns the first bytes of the 32-byte nonce at subscription. The miner submits the remaining bytes and a 100-byte solution preceded by CompactSize `64` in hexadecimal. Regtest uses 96,5 and a 68-byte solution after its upgrade at height 2001. Signet and historical mining rules are outside the supported profiles.

The v0.3.1-btg.1 archive was exercised with a CPU miner on private regtest chains. The 144,5 check replayed a historical proof. A live 144,5 GPU share and a block on a public network still need operator verification. [Recorded results](https://github.com/MentalNomad/miningcore/releases/download/v0.3.1-btg.1/btg-verification.json)

## Run the pool

1. Download the Ubuntu 26.04 x64 archive, `btg-verification.json` and `SHA256SUMS` from the [BTG prerelease](https://github.com/MentalNomad/miningcore/releases/tag/v0.3.1-btg.1). Run `sha256sum --check SHA256SUMS` in the download directory and extract the verified archive.
2. Install .NET and ASP.NET Core 10.0.16 or later in the .NET 10 series, plus the native dependencies listed in the archive's installation guide. The BTG release uses SDK 10.0.405 and targets x86-64-v2 CPUs with AES and PCLMUL. Run `./Miningcore --version` from the extracted directory. [Runtime support](https://dotnet.microsoft.com/en-us/platform/support/policy/dotnet-core)
3. Initialize PostgreSQL using the packaged `migrations/createdb.sql` for a fresh database. Existing pools should follow the database upgrade instructions for their installed version. [Database guide](database.md)
4. Copy `examples/bitcoin_gold_pool.json` to your own config. Enter your PostgreSQL and BTG RPC credentials and a receive address from the pool wallet. Mainnet RPC defaults to port 8332. The pool reads the exact reward script from Core's `validateaddress`. For multiple loaded wallets, set the daemon's `httpPath` to the wallet endpoint, such as `wallet/pool`.
5. Start `./Miningcore -c /path/to/btg.json`. The example listens on loopback ports 3857 and 3858. Point an Equihash-BTG miner at `stratum+tcp://127.0.0.1:3857` with its BTG payout address as the username. Port 3858 starts at a higher difficulty for larger miners. An optional worker name follows a dot. Set the listener address to the intended mining interface for remote workers.

The example starts with automated payments disabled. For a fresh payout database, install the wallet payout control as its separate administrator using `migrations/add_wallet_payout_control.sql`, then explicitly resume it after verifying the installation. Enable `paymentProcessing.enabled` at both cluster and pool level, set `minimumPayment` in BTG, and configure the desired payout scheme. The wallet handler uses `gettransaction` to establish coinbase maturity and `sendmany` to pay miners. The `minersPayTxFees` option belongs inside the pool's `paymentProcessing` object. Select a wallet that can spend the coinbase output. [Wallet control installation](emergency-wallet-stop.md) · [Payment configuration](../config.example.json)

## Verify a build

The acceptance script replays Bitcoin Gold mainnet block 536200 using the built native verifier. It then creates two private regtest nodes, funds a witness transaction, connects a CPU miner to the pool over Stratum, and submits an ordinary share and a block candidate. It checks the peer's tip, the transaction identifier and witness, and the destination and amount of the coinbase output. Run it from the source checkout with a Linux Miningcore build and a BTG daemon that includes a wallet.

```sh
python3 scripts/regtest/test-bitcoin-gold.py \
    --pool /opt/miningcore/Miningcore --bgoldd /opt/btg/bin/bgoldd
```

If you copy this checkout's test script outside the source tree, pass `--example /path/to/bitcoin_gold_pool.json` with a copy of the [example template](../examples/bitcoin_gold_pool.json).

The optional `--postgres-database` argument exercises PPLNS accounting in a disposable local database initialized with the Miningcore schema and a resumed wallet payout control. Supply `PGPASSWORD` for its `miningcore` role. The test matures a pool reward, orphans a second candidate and checks the payment in an independent miner wallet. The release notes identify the node binaries and scenarios exercised for each archive.

## Source lineage

| Project | Revision examined | BTG relevance |
| --- | --- | --- |
| BitcoinGold-mining reference | `46c8d38d` | Historical BTG implementation on .NET Core 2.0 |
| Original Miningcore | `v74`, archived head `a553f623` | Last original release and archived upstream |
| blackmennewstyle | `4b628c1c` | BTG job and 144,5 verifier on .NET 6 |
| NINJAK1DD | `3ffcddf6` | Maintained .NET 10 base of v0.3.1-btg.1 |
| NINJAK1DD | [`ad311081`](https://github.com/NINJAK1DD/miningcore/commit/ad31108124479f6b9f042a5932ef70f841436370) | December SDK checks, Linux runtime preflight and Ubuntu build updates in this checkout |

The BTG fork adds witness-aware coinbase serialization, Core-supplied reward scripts, the post-upgrade regtest profile, canonical solution lengths, and support for low fractional Stratum difficulties. The block header uses transaction IDs for its Merkle root. The submitted block carries full transaction witnesses. [BTG reference](https://github.com/BitcoinGold-mining/miningcore/commit/46c8d38d240e5f1b5b22a5835cef927377d79eb8) · [Original release](https://github.com/oliverw/miningcore/releases/tag/v74) · [Linked fork](https://github.com/blackmennewstyle/miningcore/tree/4b628c1c) · [Maintained base](https://github.com/NINJAK1DD/miningcore/tree/3ffcddf6c49f535de723020315e59474cc47b4b2)
