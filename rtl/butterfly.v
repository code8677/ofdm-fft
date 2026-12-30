// =============================================================================
// Module: butterfly
// Description:
//   Registered Radix-2 butterfly unit with configurable 1-bit scaling,
//   rounding, saturation, and overflow detection.
//
//     sum  = scale(a + b)
//     diff = scale(a - b)
//
// Parameters:
//   REG_OUT : 1 = Registered output (1-cycle latency, default)
//             0 = Combinational output (used inside fft_sdf_stage)
// =============================================================================
`timescale 1ns/1ps

module butterfly #(
    parameter integer DATA_W     = 16,
    parameter integer SCALE_EN   = 1,   // 1 = right-shift by 1 (/2), 0 = no shift
    parameter integer ROUND_MODE = 2,   // 0=trunc, 1=half-up, 2=half-to-even
    parameter integer SAT_EN     = 1,
    parameter integer REG_OUT    = 1
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire                      en,
    input  wire                      in_valid,
    input  wire signed [DATA_W-1:0]  a_re,
    input  wire signed [DATA_W-1:0]  a_im,
    input  wire signed [DATA_W-1:0]  b_re,
    input  wire signed [DATA_W-1:0]  b_im,
    output wire                      out_valid,
    output wire signed [DATA_W-1:0]  sum_re,
    output wire signed [DATA_W-1:0]  sum_im,
    output wire signed [DATA_W-1:0]  diff_re,
    output wire signed [DATA_W-1:0]  diff_im,
    output wire                      overflow
);
    wire signed [DATA_W:0] raw_sum_re, raw_sum_im;
    wire signed [DATA_W:0] raw_diff_re, raw_diff_im;

    wire signed [DATA_W-1:0] s_re, s_im, d_re, d_im;
    wire o_sr, o_si, o_dr, o_di;
    wire ovf_comb = o_sr | o_si | o_dr | o_di;

    complex_add_sub #(
        .DATA_W (DATA_W)
    ) u_add_sub (
        .a_re    (a_re),
        .a_im    (a_im),
        .b_re    (b_re),
        .b_im    (b_im),
        .sum_re  (raw_sum_re),
        .sum_im  (raw_sum_im),
        .diff_re (raw_diff_re),
        .diff_im (raw_diff_im)
    );

    fxp_scale #(.IN_W(DATA_W+1), .SHIFT(SCALE_EN), .OUT_W(DATA_W), .ROUND_MODE(ROUND_MODE), .SAT_EN(SAT_EN))
        u_sc_sr (.in_data(raw_sum_re),  .out_data(s_re), .overflow(o_sr));
    fxp_scale #(.IN_W(DATA_W+1), .SHIFT(SCALE_EN), .OUT_W(DATA_W), .ROUND_MODE(ROUND_MODE), .SAT_EN(SAT_EN))
        u_sc_si (.in_data(raw_sum_im),  .out_data(s_im), .overflow(o_si));
    fxp_scale #(.IN_W(DATA_W+1), .SHIFT(SCALE_EN), .OUT_W(DATA_W), .ROUND_MODE(ROUND_MODE), .SAT_EN(SAT_EN))
        u_sc_dr (.in_data(raw_diff_re), .out_data(d_re), .overflow(o_dr));
    fxp_scale #(.IN_W(DATA_W+1), .SHIFT(SCALE_EN), .OUT_W(DATA_W), .ROUND_MODE(ROUND_MODE), .SAT_EN(SAT_EN))
        u_sc_di (.in_data(raw_diff_im), .out_data(d_im), .overflow(o_di));

    generate
        if (REG_OUT != 0) begin : gen_reg
            reg                     out_valid_r;
            reg signed [DATA_W-1:0] sum_re_r, sum_im_r, diff_re_r, diff_im_r;
            reg                     ovf_r;

            always @(posedge clk) begin
                if (rst) begin
                    out_valid_r <= 1'b0;
                    sum_re_r    <= {DATA_W{1'b0}};
                    sum_im_r    <= {DATA_W{1'b0}};
                    diff_re_r   <= {DATA_W{1'b0}};
                    diff_im_r   <= {DATA_W{1'b0}};
                    ovf_r       <= 1'b0;
                end else if (en) begin
                    out_valid_r <= in_valid;
                    sum_re_r    <= s_re;
                    sum_im_r    <= s_im;
                    diff_re_r   <= d_re;
                    diff_im_r   <= d_im;
                    ovf_r       <= in_valid & ovf_comb;
                end
            end

            assign out_valid = out_valid_r;
            assign sum_re    = sum_re_r;
            assign sum_im    = sum_im_r;
            assign diff_re   = diff_re_r;
            assign diff_im   = diff_im_r;
            assign overflow  = ovf_r;
        end else begin : gen_comb
            assign out_valid = in_valid;
            assign sum_re    = s_re;
            assign sum_im    = s_im;
            assign diff_re   = d_re;
            assign diff_im   = d_im;
            assign overflow  = in_valid & ovf_comb;
        end
    endgenerate
endmodule
