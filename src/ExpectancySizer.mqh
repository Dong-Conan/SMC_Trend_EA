//+------------------------------------------------------------------+
//| ExpectancySizer.mqh                                               |
//| Expectancy-adaptive risk sizing and realized-R statistics.       |
//|                                                                   |
//| Policy (all closed EA trades, no rolling window / minimum sample): |
//|   R_i = net realized PnL of position i / planned risk at entry     |
//|   E   = mean(R_i) over all closed positions                        |
//|   - no closed trades yet: neutral (1.0x base risk)                 |
//|   - E <= 0: block new entries (exits are never blocked)            |
//|   - E > 0 : risk% = base risk% * E                                 |
//|                                                                   |
//| Live accounts persist cumulative (count, sumR) in                  |
//| Common\Files\SMCTrend\expectancy_<login>_<symbol>_<magic>.dat.     |
//| Strategy Tester runs always start from a clean state and never     |
//| read or write that file.                                          |
//+------------------------------------------------------------------+
#ifndef SMCTREND_EXPECTANCYSIZER_MQH
#define SMCTREND_EXPECTANCYSIZER_MQH

class CExpectancySizer
  {
private:
   string            m_symbol;
   long              m_magic;
   long              m_login;
   bool              m_enabled;
   bool              m_tester;
   string            m_file;
   int               m_count;
   int               m_minSamples;
   double            m_sumR;
   ulong             m_tickets[];
   ulong             m_ids[];
   double            m_risks[];

   static string     SanitizePart(const string src)
     {
      int len = StringLen(src);
      string out = "";
      for(int i = 0; i < len; i++)
        {
         ushort ch = StringGetCharacter(src, i);
         bool keep = (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') ||
                     (ch >= '0' && ch <= '9') || ch == '.' || ch == '-' || ch == '_';
         if(keep)
            out += ShortToString(ch);
         else
            out += "_";
        }
      if(out == "")
         out = "unknown";
      return out;
     }

   bool              IsTracked(const ulong id) const
     {
      int n = ArraySize(m_ids);
      for(int i = 0; i < n; i++)
        {
         if(m_ids[i] == id)
            return true;
        }
      return false;
     }

   void              AppendOpen(const ulong ticket, const ulong id, const double risk)
     {
      int n = ArraySize(m_tickets);
      ArrayResize(m_tickets, n + 1);
      ArrayResize(m_ids, n + 1);
      ArrayResize(m_risks, n + 1);
      m_tickets[n] = ticket;
      m_ids[n] = id;
      m_risks[n] = risk;
     }

   void              RemoveAt(const int idx)
     {
      int n = ArraySize(m_tickets);
      if(idx < 0 || idx >= n)
         return;
      for(int j = idx; j < n - 1; j++)
        {
         m_tickets[j] = m_tickets[j + 1];
         m_ids[j] = m_ids[j + 1];
         m_risks[j] = m_risks[j + 1];
        }
      if(n > 1)
        {
         ArrayResize(m_tickets, n - 1);
         ArrayResize(m_ids, n - 1);
         ArrayResize(m_risks, n - 1);
        }
      else
        {
         ArrayResize(m_tickets, 0);
         ArrayResize(m_ids, 0);
         ArrayResize(m_risks, 0);
        }
     }

   double            RiskFromPosition(const double sl) const
     {
      if(sl <= 0.0)
         return 0.0;
      long type = PositionGetInteger(POSITION_TYPE);
      double open = PositionGetDouble(POSITION_PRICE_OPEN);
      double volume = PositionGetDouble(POSITION_VOLUME);
      string sym = PositionGetString(POSITION_SYMBOL);
      double dist = 0.0;
      if(type == POSITION_TYPE_BUY)
         dist = open - sl;
      else if(type == POSITION_TYPE_SELL)
         dist = sl - open;
      else
         return 0.0;
      if(dist <= 0.0 || volume <= 0.0)
         return 0.0;
      double tickSize = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double tickValue = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      if(tickSize <= 0.0 || tickValue <= 0.0)
         return 0.0;
      double risk = dist / tickSize * tickValue * volume;
      if(!MathIsValidNumber(risk) || risk <= 0.0)
         return 0.0;
      return risk;
     }

   bool              LoadState(string &error)
     {
      error = "";
      int h = FileOpen(m_file, FILE_READ | FILE_TXT | FILE_ANSI | FILE_COMMON);
      if(h == INVALID_HANDLE)
        {
         error = StringFormat("cannot open expectancy state file %s err=%d", m_file, GetLastError());
         return false;
        }
      int count = -1;
      double sumR = 0.0;
      bool hasCount = false;
      bool hasSum = false;
      while(!FileIsEnding(h))
        {
         string line = FileReadString(h);
         StringTrimLeft(line);
         StringTrimRight(line);
         if(line == "" || StringGetCharacter(line, 0) == '#')
            continue;
         int p = StringFind(line, "=");
         if(p <= 0)
            continue;
         string key = StringSubstr(line, 0, p);
         string val = StringSubstr(line, p + 1);
         StringTrimLeft(key);
         StringTrimRight(key);
         StringTrimLeft(val);
         StringTrimRight(val);
         if(key == "count")
           {
            count = (int)StringToInteger(val);
            hasCount = true;
           }
         else if(key == "sum_r")
           {
            sumR = StringToDouble(val);
            hasSum = true;
           }
        }
      FileClose(h);
      if(!hasCount || !hasSum || count < 0 || !MathIsValidNumber(sumR))
        {
         error = StringFormat("invalid expectancy state file %s", m_file);
         return false;
        }
      m_count = count;
      m_sumR = sumR;
      return true;
     }

   bool              SaveState(string &error) const
     {
      error = "";
      if(!m_enabled || m_tester)
         return true;
      FolderCreate("SMCTrend", FILE_COMMON);
      int h = FileOpen(m_file, FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
      if(h == INVALID_HANDLE)
        {
         error = StringFormat("cannot write expectancy state file %s err=%d", m_file, GetLastError());
         return false;
        }
      FileWriteString(h, "# SMC Trend EA expectancy state v1\r\n");
      FileWriteString(h, "count=" + IntegerToString(m_count) + "\r\n");
      FileWriteString(h, "sum_r=" + DoubleToString(m_sumR, 10) + "\r\n");
      FileClose(h);
      return true;
     }

public:
                     CExpectancySizer()
     {
      Reset();
     }

   void              Reset()
     {
      m_symbol = "";
      m_magic = 0;
      m_login = 0;
      m_enabled = false;
      m_tester = true;
      m_file = "";
      m_count = 0;
      m_minSamples = 0;
      m_sumR = 0.0;
      ArrayResize(m_tickets, 0);
      ArrayResize(m_ids, 0);
      ArrayResize(m_risks, 0);
     }

   bool              Init(const string symbol, const long magic, const long login,
                          const bool enabled, const bool tester, const int minSamples, string &error)
     {
      Reset();
      error = "";
      m_symbol = symbol;
      m_magic = magic;
      m_login = login;
      m_enabled = enabled;
      m_tester = tester;
      m_minSamples = (minSamples < 0 ? 0 : minSamples);
      if(!enabled)
         return true;

      m_file = "SMCTrend\\expectancy_" + SanitizePart(IntegerToString(login)) + "_" +
               SanitizePart(symbol) + "_" + SanitizePart(IntegerToString(magic)) + ".dat";
      if(tester)
         return true;
      if(!FileIsExist(m_file, FILE_COMMON))
         return true;
      if(!LoadState(error))
        {
         m_count = 0;
         m_sumR = 0.0;
         return false;
        }
      return true;
     }

   // Adopt positions that were already open when the EA started (live restart).
   // Returns number adopted; error carries a non-fatal warning if a position had no usable SL.
   int               AdoptExistingPositions(string &error)
     {
      error = "";
      if(!m_enabled)
         return 0;
      int added = 0;
      int skipped = 0;
      for(int i = PositionsTotal() - 1; i >= 0; i--)
        {
         ulong ticket = PositionGetTicket(i);
         if(ticket == 0)
            continue;
         if(PositionGetInteger(POSITION_MAGIC) != m_magic)
            continue;
         if(PositionGetString(POSITION_SYMBOL) != m_symbol)
            continue;
         ulong id = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
         if(IsTracked(id))
            continue;
         double risk = RiskFromPosition(PositionGetDouble(POSITION_SL));
         if(risk <= 0.0)
           {
            skipped++;
            continue;
           }
         AppendOpen(ticket, id, risk);
         added++;
        }
      if(skipped > 0)
         error = StringFormat("adopted %d positions; skipped %d with no usable SL risk", added, skipped);
      return added;
     }

   // Register the position(s) just opened by this EA. riskMoney is the planned loss at entry.
   // Returns false if no untracked own position can be found.
   bool              RegisterNewPosition(const double riskMoney, string &error)
     {
      error = "";
      if(!m_enabled)
         return true;
      if(!MathIsValidNumber(riskMoney) || riskMoney <= 0.0)
        {
         error = "invalid risk money for expectancy tracker";
         return false;
        }
      int added = 0;
      for(int i = PositionsTotal() - 1; i >= 0; i--)
        {
         ulong ticket = PositionGetTicket(i);
         if(ticket == 0)
            continue;
         if(PositionGetInteger(POSITION_MAGIC) != m_magic)
            continue;
         if(PositionGetString(POSITION_SYMBOL) != m_symbol)
            continue;
         ulong id = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
         if(IsTracked(id))
            continue;
         AppendOpen(ticket, id, riskMoney);
         added++;
        }
      if(added == 0)
        {
         error = "opened position not found for expectancy tracking";
         return false;
        }
      if(added > 1)
         error = StringFormat("warning: %d untracked positions adopted with the same risk reference", added);
      return true;
     }

   // Detect closed tracked positions, realize their net R and return the new events.
   int               Sync(double &closedRs[], double &closedNets[], double &closedRisks[],
                          ulong &closedIds[], string &error)
     {
      ArrayResize(closedRs, 0);
      ArrayResize(closedNets, 0);
      ArrayResize(closedRisks, 0);
      ArrayResize(closedIds, 0);
      error = "";
      if(!m_enabled)
         return 0;
      int closed = 0;
      for(int i = ArraySize(m_tickets) - 1; i >= 0; i--)
        {
         ulong ticket = m_tickets[i];
         ulong id = m_ids[i];
         double risk = m_risks[i];
         if(PositionSelectByTicket(ticket))
            continue;
         if(!HistorySelectByPosition((long)id))
            continue;
         int deals = HistoryDealsTotal();
         if(deals <= 0)
            continue;
         double net = 0.0;
         for(int k = 0; k < deals; k++)
           {
            ulong deal = HistoryDealGetTicket(k);
            if(deal == 0)
               continue;
            net += HistoryDealGetDouble(deal, DEAL_PROFIT);
            net += HistoryDealGetDouble(deal, DEAL_SWAP);
            net += HistoryDealGetDouble(deal, DEAL_COMMISSION);
            net += HistoryDealGetDouble(deal, DEAL_FEE);
           }
         if(!MathIsValidNumber(net) || risk <= 0.0 || !MathIsValidNumber(risk))
            continue;
         double r = net / risk;
         m_count++;
         m_sumR += r;

         ArrayResize(closedRs, closed + 1);
         ArrayResize(closedNets, closed + 1);
         ArrayResize(closedRisks, closed + 1);
         ArrayResize(closedIds, closed + 1);
         closedRs[closed] = r;
         closedNets[closed] = net;
         closedRisks[closed] = risk;
         closedIds[closed] = id;
         closed++;

         RemoveAt(i);
        }
      if(closed > 0)
        {
         string saveErr = "";
         if(!SaveState(saveErr))
            error = saveErr;
        }
      return closed;
     }

   bool              Enabled() const
     {
      return m_enabled;
     }

   int               Count() const
     {
      return m_count;
     }

   int               MinSamples() const
     {
      return m_minSamples;
     }

   double            SumR() const
     {
      return m_sumR;
     }

   double            ExpectancyR() const
     {
      if(m_count <= 0)
         return 0.0;
      return m_sumR / (double)m_count;
     }

   // Risk-mode name for journal diagnostics.
   // neutral: no closed trade yet; warming_up: fewer than MinSamples closed trades;
   // scaled: enough samples and E>0; probe: enough samples and E<=0 (small size only).
   string            ModeName() const
     {
      if(!m_enabled)
         return "off";
      if(m_count <= 0)
         return "neutral";
      if(m_count < m_minSamples)
         return "warming_up";
      double e = ExpectancyR();
      if(!MathIsValidNumber(e))
         return "invalid";
      if(e <= 0.0)
         return "probe";
      return "scaled";
     }

   bool              IsProbe() const
     {
      return (ModeName() == "probe");
     }

   // Gate for new entries. Empty history or fewer than MinSamples closed trades is neutral.
   // With enough samples: E>0 scales normally, E<=0 is still allowed as a small probe.
   // Only an invalid expectancy value blocks entries outright.
   bool              EntryAllowed(string &reason) const
     {
      reason = "";
      if(!m_enabled || m_count <= 0 || m_count < m_minSamples)
         return true;
      double e = ExpectancyR();
      if(!MathIsValidNumber(e))
        {
         reason = "expectancy_invalid";
         return false;
        }
      return true;
     }

   // Risk multiplier: 1.0 while neutral/warming up, 0 in probe mode (E<=0 with
   // enough samples), otherwise E (in R). Probe entries use the probe risk % instead.
   double            RiskMultiplier() const
     {
      if(!m_enabled || m_count <= 0 || m_count < m_minSamples)
         return 1.0;
      double e = ExpectancyR();
      if(!MathIsValidNumber(e) || e <= 0.0)
         return 0.0;
      return e;
     }

   string            FilePath() const
     {
      return m_file;
     }
  };

#endif // SMCTREND_EXPECTANCYSIZER_MQH
