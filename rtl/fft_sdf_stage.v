// =============================================================================
// Module: fft_sdf_stage
// Description:
//   Single stage of the 64-point Radix-2 DIF Single-path Delay Feedback (SDF)
//   pipelined FFT architecture.
//
// Stage Mapping (STAGE_ID = 0..5):
//   0: DELAY_LEN=32, ROM addr = k<<0, 3-cycle complex_multiplier (W_64^0..31)
//   1: DELAY_LEN=16, ROM addr = k<<1, 3-cycle complex_multiplier (W_32^0..15)
//   2: DELAY_LEN=8,  ROM addr = k<<2, 3-cycle complex_multiplier (W_16^0..7)
//   3: DELAY_LEN=4,  ROM addr = k<<3, 3-cycle complex_multiplier (W_8^0..3)
//   4: DELAY_LEN=2,  exact trivial rotator (k=0 -> +1, k=1 -> -j), 1-cycle reg
//   5: DELAY_LEN=1,  unity passthrough (W_2^0 = 1), 1-cycle output reg
//
// Features:
//   - Zero-gap continuous streaming at 1 complex sample/clock
//   - Clean drain of pending `diff` samples during inter-frame gaps
//   - Arbitrary intra-frame `in_valid` bubble tolerance
//   - Full synchronous stall via clock-enable `en` (backpressure)
//   - Cycle-aligned `sum` bypass and `diff` twiddle-multiply paths
//   - Exact overflow flag propagation
// =============================================================================
`timescale 1ns/1ps

module fft_sdf_stage #(
    parameter integer DATA_W         = 16,
    parameter integer TW_W           = 16,
    parameter integer STAGE_ID       = 0,
    parameter integer SCALE_EN       = 1,
    parameter integer ROUND_MODE     = 2,
    parameter integer SAT_EN         = 1,
    parameter integer USE_GAUSS_MULT = 0,
    parameter         TW_FILE        = "coefficients/twiddle_factors.mem"
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire                      en,
    input  wire                      in_valid,
    input  wire signed [DATA_W-1:0]  in_re,
    input  wire signed [DATA_W-1:0]  in_im,
    input  wire                      in_overflow,
    output wire                      out_valid,
    output wire signed [DATA_W-1:0]  out_re,
    output wire signed [DATA_W-1:0]  out_im,
    output wire                      out_overflow
);
    localparam integer DELAY_LEN = (32 >> STAGE_ID);
    localparam integer BLOCK_LEN = (2 * DELAY_LEN);
    // Counter widths safely >= 1 bit even for DELAY_LEN = 1
    localparam integer IDX_W = (BLOCK_LEN <= 2)  ? 1 :
                               (BLOCK_LEN <= 4)  ? 2 :
                               (BLOCK_LEN <= 8)  ? 3 :
                               (BLOCK_LEN <= 16) ? 4 :
                               (BLOCK_LEN <= 32) ? 5 : 6;
    localparam integer DRN_W = (DELAY_LEN <= 1)  ? 1 :
                               (DELAY_LEN <= 2)  ? 2 :
                               (DELAY_LEN <= 4)  ? 3 :
                               (DELAY_LEN <= 8)  ? 4 :
                               (DELAY_LEN <= 16) ? 5 : 6;
    localparam integer TW_CNT_W = (DELAY_LEN <= 2)  ? 1 :
                                  (DELAY_LEN <= 4)  ? 2 :
                                  (DELAY_LEN <= 8)  ? 3 :
                                  (DELAY_LEN <= 16) ? 4 : 5;
    localparam [DRN_W-1:0] DELAY_LEN_VEC = DELAY_LEN;

    // -------------------------------------------------------------------------
    // SDF Control State:
    //   in_idx    : 0 .. 2*DELAY_LEN - 1 (position within current 2L block)
    //   drain_rem : 0 .. DELAY_LEN (pending diffs at head of FIFO)
    //   tw_cnt    : 0 .. DELAY_LEN - 1 (twiddle index for draining diff)
    // -------------------------------------------------------------------------
    reg [IDX_W-1:0]    in_idx;
    reg [DRN_W-1:0]    drain_rem;
    reg [TW_CNT_W-1:0] tw_cnt;

    wire bf_phase    = (in_idx >= DELAY_LEN);
    wire draining    = (drain_rem != {DRN_W{1'b0}});

    // Mutually exclusive control pulses
    wire do_bf       = in_valid && bf_phase;
    wire do_drain    = (!bf_phase) && draining;
    wire do_fill     = in_valid && (!bf_phase);

    wire fifo_rd_en  = do_bf || do_drain;
    wire fifo_wr_en  = do_bf || do_fill;

    // Show-ahead FIFO outputs (x[n] during do_bf, diff[n] during do_drain)
    wire signed [DATA_W-1:0] fifo_rd_re;
    wire signed [DATA_W-1:0] fifo_rd_im;

    // Combinational Radix-2 butterfly (0-cycle so diff enters FIFO immediately)
    wire signed [DATA_W-1:0] bf_sum_re, bf_sum_im;
    wire signed [DATA_W-1:0] bf_diff_re, bf_diff_im;
    wire                     bf_ovf;
    wire                     bf_dummy_valid;

    butterfly #(
        .DATA_W     (DATA_W),
        .SCALE_EN   (SCALE_EN),
        .ROUND_MODE (ROUND_MODE),
        .SAT_EN     (SAT_EN),
        .REG_OUT    (0)
    ) u_bf (
        .clk       (clk),
        .rst       (rst),
        .en        (en),
        .in_valid  (do_bf),
        .a_re      (fifo_rd_re),
        .a_im      (fifo_rd_im),
        .b_re      (in_re),
        .b_im      (in_im),
        .out_valid (bf_dummy_valid),
        .sum_re    (bf_sum_re),
        .sum_im    (bf_sum_im),
        .diff_re   (bf_diff_re),
        .diff_im   (bf_diff_im),
        .overflow  (bf_ovf)
    );

    // FIFO write mux: diff during butterfly, incoming sample during fill phase
    wire signed [DATA_W-1:0] fifo_wr_re = do_bf ? bf_diff_re : in_re;
    wire signed [DATA_W-1:0] fifo_wr_im = do_bf ? bf_diff_im : in_im;

    delay_line #(
        .DATA_W (DATA_W),
        .DEPTH  (DELAY_LEN)
    ) u_delay (
        .clk   (clk),
        .rst   (rst),
        .en    (en),
        .wr_en (fifo_wr_en),
        .wr_re (fifo_wr_re),
        .wr_im (fifo_wr_im),
        .rd_en (fifo_rd_en),
        .rd_re (fifo_rd_re),
        .rd_im (fifo_rd_im)
    );

    // 1-bit shadow FIFO propagating per-sample overflow flags alongside data
    wire fifo_rd_ovf;
    wire fifo_wr_ovf = do_bf ? (bf_ovf | in_overflow | fifo_rd_ovf) : in_overflow;

    wire signed [0:0] ovf_wr_s = fifo_wr_ovf;
    wire signed [0:0] ovf_im_s = 1'sb0;
    wire signed [0:0] ovf_rd_s;
    wire signed [0:0] ovf_rd_im_unused;
    delay_line #(
        .DATA_W (1),
        .DEPTH  (DELAY_LEN)
    ) u_ovf_delay (
        .clk   (clk),
        .rst   (rst),
        .en    (en),
        .wr_en (fifo_wr_en),
        .wr_re (ovf_wr_s),
        .wr_im (ovf_im_s),
        .rd_en (fifo_rd_en),
        .rd_re (ovf_rd_s),
        .rd_im (ovf_rd_im_unused)
    );
    assign fifo_rd_ovf = ovf_rd_s[0];

    wire sum_ovf_now  = do_bf    & (bf_ovf | in_overflow | fifo_rd_ovf);
    wire diff_ovf_now = do_drain & fifo_rd_ovf;

    // Control counter updates
    always @(posedge clk) begin
        if (rst) begin
            in_idx    <= {IDX_W{1'b0}};
            drain_rem <= {DRN_W{1'b0}};
            tw_cnt    <= {TW_CNT_W{1'b0}};
        end else if (en) begin
            if (in_valid) begin
                if (in_idx == BLOCK_LEN - 1) begin
                    in_idx    <= {IDX_W{1'b0}};
                    drain_rem <= DELAY_LEN_VEC;
                    tw_cnt    <= {TW_CNT_W{1'b0}};
                end else begin
                    in_idx <= in_idx + 1'b1;
                end
            end

            if (do_drain) begin
                drain_rem <= drain_rem - 1'b1;
                if (tw_cnt == DELAY_LEN - 1)
                    tw_cnt <= {TW_CNT_W{1'b0}};
                else
                    tw_cnt <= tw_cnt + 1'b1;
            end
        end
    end

    // -------------------------------------------------------------------------
    // Twiddle Factor Multiply + Latency-Matched Bypass Path
    // -------------------------------------------------------------------------
    generate
        if (STAGE_ID <= 3) begin : gen_rom_mult
            // Stride = 2^STAGE_ID into 32-entry W_64^0..31 ROM
            wire [4:0] tw_addr;
            if (STAGE_ID == 0) begin : gen_addr0
                assign tw_addr = tw_cnt;
            end else if (STAGE_ID == 1) begin : gen_addr1
                assign tw_addr = {tw_cnt, 1'b0};
            end else if (STAGE_ID == 2) begin : gen_addr2
                assign tw_addr = {tw_cnt, 2'b00};
            end else begin : gen_addr3
                assign tw_addr = {tw_cnt, 3'b000};
            end

            wire signed [TW_W-1:0] tw_re, tw_im;
            twiddle_rom #(
                .TW_W      (TW_W),
                .DEPTH     (32),
                .ADDR_W    (5),
                .INIT_FILE (TW_FILE)
            ) u_tw_rom (
                .addr (tw_addr),
                .w_re (tw_re),
                .w_im (tw_im)
            );

            wire                     m_valid;
            wire signed [DATA_W-1:0] m_re, m_im;
            wire                     m_ovf;

            complex_multiplier #(
                .DATA_W         (DATA_W),
                .TW_W           (TW_W),
                .ROUND_MODE     (ROUND_MODE),
                .SAT_EN         (SAT_EN),
                .USE_GAUSS_MULT (USE_GAUSS_MULT)
            ) u_cmult (
                .clk       (clk),
                .rst       (rst),
                .en        (en),
                .in_valid  (do_drain),
                .a_re      (fifo_rd_re),
                .a_im      (fifo_rd_im),
                .w_re      (tw_re),
                .w_im      (tw_im),
                .out_valid (m_valid),
                .out_re    (m_re),
                .out_im    (m_im),
                .overflow  (m_ovf)
            );

            // 3-cycle latency-matching bypass pipeline for unmultiplied `sum`
            // plus 3-cycle shadow pipeline for `diff_ovf_now`
            reg [2:0]                byp_v;
            reg signed [DATA_W-1:0]  byp_re [0:2];
            reg signed [DATA_W-1:0]  byp_im [0:2];
            reg [2:0]                byp_ovf;
            reg [2:0]                diff_ovf_pipe;

            integer p;
            always @(posedge clk) begin
                if (rst) begin
                    byp_v         <= 3'b000;
                    byp_ovf       <= 3'b000;
                    diff_ovf_pipe <= 3'b000;
                    for (p = 0; p < 3; p = p + 1) begin
                        byp_re[p] <= {DATA_W{1'b0}};
                        byp_im[p] <= {DATA_W{1'b0}};
                    end
                end else if (en) begin
                    byp_v[0]         <= do_bf;
                    byp_re[0]        <= bf_sum_re;
                    byp_im[0]        <= bf_sum_im;
                    byp_ovf[0]       <= sum_ovf_now;
                    diff_ovf_pipe[0] <= diff_ovf_now;
                    for (p = 1; p < 3; p = p + 1) begin
                        byp_v[p]         <= byp_v[p-1];
                        byp_re[p]        <= byp_re[p-1];
                        byp_im[p]        <= byp_im[p-1];
                        byp_ovf[p]       <= byp_ovf[p-1];
                        diff_ovf_pipe[p] <= diff_ovf_pipe[p-1];
                    end
                end
            end

            // m_valid and byp_v[2] are guaranteed mutually exclusive.
            assign out_valid    = m_valid | byp_v[2];
            assign out_re       = m_valid ? m_re : byp_re[2];
            assign out_im       = m_valid ? m_im : byp_im[2];
            assign out_overflow = m_valid ? (m_ovf | diff_ovf_pipe[2]) : byp_ovf[2];

        end else if (STAGE_ID == 4) begin : gen_trivial_rot
            // Exact W_4^0 = +1, W_4^1 = -j: (r + j*i)*(-j) = i + j*(-r)
            wire signed [DATA_W:0]   neg_dr = -({fifo_rd_re[DATA_W-1], fifo_rd_re});
            wire signed [DATA_W-1:0] neg_dr_sat;
            wire                     neg_ovf;

            fxp_saturate #(
                .IN_W   (DATA_W + 1),
                .OUT_W  (DATA_W),
                .SAT_EN (SAT_EN)
            ) u_neg_sat (
                .in_data  (neg_dr),
                .out_data (neg_dr_sat),
                .overflow (neg_ovf)
            );

            wire rot_sel = tw_cnt[0];
            wire signed [DATA_W-1:0] d_out_re = rot_sel ? fifo_rd_im : fifo_rd_re;
            wire signed [DATA_W-1:0] d_out_im = rot_sel ? neg_dr_sat : fifo_rd_im;
            wire                     d_ovf    = rot_sel ? (diff_ovf_now | neg_ovf) : diff_ovf_now;

            reg                     out_v_r;
            reg signed [DATA_W-1:0] out_re_r, out_im_r;
            reg                     out_ovf_r;

            always @(posedge clk) begin
                if (rst) begin
                    out_v_r   <= 1'b0;
                    out_re_r  <= {DATA_W{1'b0}};
                    out_im_r  <= {DATA_W{1'b0}};
                    out_ovf_r <= 1'b0;
                end else if (en) begin
                    out_v_r   <= do_bf | do_drain;
                    out_re_r  <= do_drain ? d_out_re : bf_sum_re;
                    out_im_r  <= do_drain ? d_out_im : bf_sum_im;
                    out_ovf_r <= do_drain ? d_ovf    : sum_ovf_now;
                end
            end

            assign out_valid    = out_v_r;
            assign out_re       = out_re_r;
            assign out_im       = out_im_r;
            assign out_overflow = out_ovf_r;

        end else begin : gen_unity
            // Stage 5 (DELAY_LEN = 1): W_2^0 = 1 (zero multipliers, 1-cycle output reg)
            reg                     out_v_r;
            reg signed [DATA_W-1:0] out_re_r, out_im_r;
            reg                     out_ovf_r;

            always @(posedge clk) begin
                if (rst) begin
                    out_v_r   <= 1'b0;
                    out_re_r  <= {DATA_W{1'b0}};
                    out_im_r  <= {DATA_W{1'b0}};
                    out_ovf_r <= 1'b0;
                end else if (en) begin
                    out_v_r   <= do_bf | do_drain;
                    out_re_r  <= do_drain ? fifo_rd_re : bf_sum_re;
                    out_im_r  <= do_drain ? fifo_rd_im : bf_sum_im;
                    out_ovf_r <= do_drain ? diff_ovf_now : sum_ovf_now;
                end
            end

            assign out_valid    = out_v_r;
            assign out_re       = out_re_r;
            assign out_im       = out_im_r;
            assign out_overflow = out_ovf_r;
        end
    endgenerate
endmodule
