# TinyNet: A Small Network for Testing

## Abstract

TinyNet is a two-layer network for demonstrating note-taking. It reaches 91.2% accuracy on the Toy dataset of 500 samples, improving over the baseline of 88.0%. Training used a learning rate of 0.001 for 10 epochs.

## 1 Introduction

Existing baselines plateau near 88.0% on the Toy dataset. We ask whether a two-layer design can exceed them without extra data.

## 2 Methods

We train TinyNet with stochastic gradient descent, learning rate 0.001, batch size 32, for 10 epochs on the Toy dataset (500 samples, 10 classes).

## 3 Results

TinyNet reaches 91.2% accuracy versus the 88.0% baseline. The gain is largest on the two hardest classes.

## 4 Conclusion

The two-layer design helps on small datasets. Limitation: results are only demonstrated on the Toy dataset and may not transfer.
