// =============================================================================
// Module: delay_line
// Description:
//   Parameterized synchronous show-ahead (FWFT) circular FIFO delay line
//   used inside each Radix-2 SDF stage.
//
//   Why FIFO instead of a rigid shift register?
//     - Zero-gap continuous streaming: simultaneous push & pop when full!
//     - Cleanly drains pending `diff` samples during inter-frame gaps
//       (in_valid = 0) without misaligning sample indices.
//     - Cleanly stalls on downstream backpressure (en = 0).
//
//   Handles DEPTH = 1 .. 32 cleanly with exact occupancy <= DEPTH.
// =============================================================================
`timescale 1ns/1ps

module delay_line #(
    parameter integer DATA_W = 16,
    parameter integer DEPTH  = 32
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire                      en,
    input  wire                      wr_en,
    input  wire signed [DATA_W-1:0]  wr_re,
    input  wire signed [DATA_W-1:0]  wr_im,
    input  wire                      rd_en,
    output wire signed [DATA_W-1:0]  rd_re,
    output wire signed [DATA_W-1:0]  rd_im
);
    // Helper function for ceiling log2 (minimum 1 bit)
    function integer clog2;
        input integer val;
        integer i;
        begin
            clog2 = 0;
            for (i = val - 1; i > 0; i = i >> 1)
                clog2 = clog2 + 1;
            if (clog2 == 0)
                clog2 = 1;
        end
    endfunction

    generate
        if (DEPTH == 1) begin : gen_depth1
            reg signed [DATA_W-1:0] reg_re;
            reg signed [DATA_W-1:0] reg_im;

            assign rd_re = reg_re;
            assign rd_im = reg_im;

            always @(posedge clk) begin
                if (rst) begin
                    reg_re <= {DATA_W{1'b0}};
                    reg_im <= {DATA_W{1'b0}};
                end else if (en && wr_en) begin
                    reg_re <= wr_re;
                    reg_im <= wr_im;
                end
            end
        end else begin : gen_fifo
            localparam integer ADDR_W = clog2(DEPTH);

            reg signed [DATA_W-1:0] mem_re [0:DEPTH-1];
            reg signed [DATA_W-1:0] mem_im [0:DEPTH-1];
            reg [ADDR_W-1:0] wr_ptr;
            reg [ADDR_W-1:0] rd_ptr;

            integer idx;

            // Show-ahead read: head sample is immediately visible before posedge pop.
            assign rd_re = mem_re[rd_ptr];
            assign rd_im = mem_im[rd_ptr];

            always @(posedge clk) begin
                if (rst) begin
                    wr_ptr <= {ADDR_W{1'b0}};
                    rd_ptr <= {ADDR_W{1'b0}};
                    for (idx = 0; idx < DEPTH; idx = idx + 1) begin
                        mem_re[idx] <= {DATA_W{1'b0}};
                        mem_im[idx] <= {DATA_W{1'b0}};
                    end
                end else if (en) begin
                    if (wr_en) begin
                        mem_re[wr_ptr] <= wr_re;
                        mem_im[wr_ptr] <= wr_im;
                        if (wr_ptr == DEPTH - 1)
                            wr_ptr <= {ADDR_W{1'b0}};
                        else
                            wr_ptr <= wr_ptr + 1'b1;
                    end
                    if (rd_en) begin
                        if (rd_ptr == DEPTH - 1)
                            rd_ptr <= {ADDR_W{1'b0}};
                        else
                            rd_ptr <= rd_ptr + 1'b1;
                    end
                end
            end
        end
    endgenerate
endmodule
